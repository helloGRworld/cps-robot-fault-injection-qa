"""차량 SW QA #7 게이트 — 가상 차량 gPTP 시간 동기화의 수치 계약.

`gptp_sim.run_experiment()` 결과(run.json)를 입력으로 메시지 코덱·포트 감독
동작(임계·검증 순서·복구), 정상 동기화 3갈래, 결함 12종 + 의도된 한계 1종,
정상 대조, 재현·설정 계약을 채점하고 `gate.json` 과 텍스트 요약을 남긴다.
하나라도 깨지면 종료 코드 1.

    python3 experiments/vehicle_sw/time_sync_gptp/gate_gptp07.py \\
        --json reports/vehicle-sw-gptp07/run.json \\
        --gate-json reports/vehicle-sw-gptp07/gate.json \\
        --txt reports/vehicle-sw-gptp07/gate-run.txt
    python3 experiments/vehicle_sw/time_sync_gptp/gate_gptp07.py \\
        --from-json reports/vehicle-sw-gptp07/run.json
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import math
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Any

if str(Path(__file__).resolve().parents[3]) not in sys.path:
    sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from experiments.vehicle_sw.time_sync_gptp import gptp as F
from experiments.vehicle_sw.time_sync_gptp import gptp_sim as M
from experiments.vehicle_sw.time_sync_gptp.gptp import (
    BRIDGE_RESIDENCE_NS,
    FOLLOW_UP_DELAY_MS,
    GM_BRIDGE_DELAY_NS,
    GM_EPOCH_NS,
    LINK_DELAY_NS,
    DecodeError,
    GptpPort,
    PortStatus,
    build_announce,
    build_follow_up,
    build_sync,
    bytes_to_port_identity,
    bytes_to_timestamp,
    correction_overflowed,
    correction_raw_to_ns,
    decode_message,
    encode_message,
    ns_to_correction_raw,
    port_identity_to_bytes,
    timestamp_to_bytes,
)

ROOT = Path(__file__).resolve().parents[3]
SCHEMA_VERSION = 1
DEFAULT_JSON = ROOT / "reports" / "vehicle-sw-gptp07" / "run.json"
DEFAULT_GATE_JSON = ROOT / "reports" / "vehicle-sw-gptp07" / "gate.json"
DEFAULT_TXT = ROOT / "reports" / "vehicle-sw-gptp07" / "gate-run.txt"

EXPECTED_TYPES: dict[str, int] = {
    "sync": 0x00,
    "pdelay_req": 0x02,
    "pdelay_resp": 0x03,
    "follow_up": 0x08,
    "pdelay_resp_follow_up": 0x0A,
    "announce": 0x0B,
}
EXPECTED_BODY_LEN: dict[str, int] = {
    "0": 10,
    "2": 10,
    "8": 10,
    "3": 20,
    "10": 20,
    "11": 30,
}
EXPECTED_SIZES: dict[str, int] = {
    "sync": 44,
    "follow_up": 44,
    "pdelay_req": 44,
    "pdelay_resp": 54,
    "pdelay_resp_follow_up": 54,
    "announce": 64,
}
EXPECTED_HEX: dict[str, str] = {
    "sync": (
        "1002002C0000020000000000070800000000000000"
        "1B19FFFE0000010001004200FD00000000000000000000"
    ),
    "follow_up": (
        "1802002C0000020000000000070800000000000000"
        "1B19FFFE0000010001004202FD00006553F10007735940"
    ),
    "pdelay_req": (
        "1202002C0000000000000000000000000000000000"
        "EC00010000000100010007050000000000000000000000"
    ),
    "pdelay_resp": (
        "130200360000000000000000000000000000000000"
        "80C2FFFE00001000010007050000006553F10007735B34"
        "00EC0001000000010001"
    ),
    "pdelay_resp_follow_up": (
        "1A0200360000000000000000000000000000000000"
        "80C2FFFE00001000010007050000006553F10007735BFC"
        "00EC0001000000010001"
    ),
    "announce": (
        "1B0200400000000000000000000000000000000000"
        "1B19FFFE00000100010001050000006553F10007735940"
        "000000800000004A80001B19FFFE000001000020"
    ),
}
EXPECTED_OVERFLOW_RAW = -9223372036736911009
EXPECTED_OVERFLOW_NS = -140737488353530

THRESHOLD_CONTRACT: dict[str, float] = {
    "sync_interval_ms": 125.0,
    "announce_interval_ms": 250.0,
    "pdelay_interval_ms": 500.0,
    "sync_timeout_ms": 1_000.0,
    "follow_up_timeout_ms": 50.0,
    "pdelay_timeout_ms": 150.0,
    "pdelay_retry_ms": 100.0,
    "gm_timeout_ms": 750.0,
    "failover_limit_ms": 1_000.0,
    "failover_margin_ms": 250.0,
    "drift_limit_ppm": 100.0,
    "offset_alarm_ns": 1_500.0,
    "lock_band_ns": 500.0,
    "step_threshold_ns": 100_000.0,
    "max_correction_ns": 1_000_000.0,
}
ENV_CONTRACT: dict[str, float] = {
    "gm_bridge_delay_ns": 600.0,
    "bridge_residence_ns": 1_200.0,
    "bridge_residence_jitter_ns": 200.0,
    "link_delay_ns": 500.0,
    "pdelay_turnaround_ns": 200.0,
    "follow_up_delay_ms": 0.2,
    "announce_delay_ms": 0.15,
    "initial_offset_limit_ns": 5_000_000.0,
    "normal_drift_limit_ppm": 20.0,
    "drift_extra_ppm": 230.0,
    "step_forward_ns": 5_000_000.0,
    "step_backward_ns": -3_000_000.0,
    "asym_burst_ns": 4_000.0,
    "standing_asym_ns": 600.0,
    "inversion_backward_ns": -2_000_000.0,
    "slow_failover_ms": 1_800.0,
    "fast_failover_ms": 100.0,
    "fault_start_ms": 1_500.0,
    "sync_drop_last_ms": 2_625.0,
    "asym_burst_last_ms": 1_875.0,
}

# 시나리오별 계약: 사유·기대 사유 횟수·지연 중앙(ms)·지연 창(ms)·최종 오프셋 범위(ns)
SCENARIO_CONTRACT: dict[str, dict[str, Any]] = {
    "sync_timeout": {
        "reason": "sync_timeout",
        "reason_count": 200,
        "median": 875.002,
        "window": (870.0, 880.0),
        "offset_range": (0, 0),
    },
    "followup_missing": {
        "reason": "followup_missing",
        "reason_count": 200,
        "median": 50.002,
        "window": (48.0, 52.0),
        "offset_range": (0, 0),
    },
    "pdelay_timeout": {
        "reason": "pdelay_timeout",
        "reason_count": 200,
        "median": 160.154,
        "window": (155.0, 165.0),
        "offset_range": (0, 0),
    },
    "clock_drift_excess": {
        "reason": "clock_drift_excess",
        "reason_count": 200,
        "median": 125.202,
        "window": (120.0, 130.0),
        "offset_range": (0, 0),
    },
    "asymmetric_path_delay": {
        "reason": "asymmetric_path_delay",
        "reason_count": 800,
        "median": 0.206,
        "window": (0.1, 0.4),
        "offset_range": (0, 0),
    },
    "step_jump_forward": {
        "reason": "step_jump_forward",
        "reason_count": 200,
        "median": 125.202,
        "window": (120.0, 130.0),
        "offset_range": (0, 0),
    },
    "step_jump_backward": {
        "reason": "step_jump_backward",
        "reason_count": 200,
        "median": 125.202,
        "window": (120.0, 130.0),
        "offset_range": (0, 0),
    },
    "timestamp_inversion": {
        "reason": "timestamp_inversion",
        "reason_count": 200,
        "median": 0.202,
        "window": (0.1, 0.4),
        "offset_range": (0, 0),
    },
    "domain_id_mismatch": {
        "reason": "domain_id_mismatch",
        "reason_count": 400,
        "median": 1.002,
        "window": (0.5, 1.5),
        "offset_range": (0, 0),
    },
    "gm_failover_slow": {
        "reason": "gm_failover_slow",
        "reason_count": 200,
        "median": 800.15,
        "window": (790.0, 810.0),
        "offset_range": (0, 0),
    },
    "sequence_id_dup_or_skip": {
        "reason": "sequence_id_dup_or_skip",
        "reason_count": 200,
        "median": 0.502,
        "window": (0.0, 1.1),
        "offset_range": (0, 0),
    },
    "correction_field_overflow": {
        "reason": "correction_field_overflow",
        "reason_count": 200,
        "median": 0.202,
        "window": (0.1, 0.4),
        "offset_range": (0, 0),
    },
    "standing_asymmetry_600ns_unseen": {
        "reason": None,
        "reason_count": 0,
        "median": None,
        "window": (0.0, 0.0),
        "offset_range": (-700, -500),
    },
}

NORMAL_LOCK_TIME = {
    "normal_initial_lock_steady": 250.2025,
    "normal_pdelay_refresh": 250.2025,
    "normal_fast_gm_failover": 1850.2025,
}
NORMAL_ACCEPTED_SYNCS = {
    "normal_initial_lock_steady": 18_400,
    "normal_pdelay_refresh": 16_000,
    "normal_fast_gm_failover": 17_600,
}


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


# ── 코덱 계약 ──────────────────────────────────────────────────────────────
def _decode_reason(raw: bytes) -> str:
    try:
        decode_message(raw)
    except DecodeError as exc:
        return exc.reason
    return "ok"


def _codec_checks(checks: list[dict[str, Any]], run: dict[str, Any]) -> None:
    vec = run.get("vectors", {})
    _add(
        checks,
        "codec_header_len_34",
        "codec",
        "gPTP 헤더 34바이트",
        34,
        vec.get("header_len"),
        vec.get("header_len") == 34 and F.HEADER_LEN == 34,
    )
    _add(
        checks,
        "codec_body_len",
        "codec",
        (
            "본문 길이 표(Sync·Follow_Up·Pdelay_Req 10 · "
            "Resp·Resp_Follow_Up 20 · Announce 30)"
        ),
        EXPECTED_BODY_LEN,
        vec.get("body_len"),
        vec.get("body_len") == EXPECTED_BODY_LEN,
    )
    _add(
        checks,
        "codec_message_types",
        "codec",
        (
            "메시지 타입 여섯 개(Sync 0x00 · Pdelay_Req 0x02 · "
            "Pdelay_Resp 0x03 · Follow_Up 0x08 · "
            "Pdelay_Resp_Follow_Up 0x0A · Announce 0x0B)"
        ),
        EXPECTED_TYPES,
        vec.get("message_types"),
        vec.get("message_types") == EXPECTED_TYPES,
    )
    _add(
        checks,
        "codec_two_step_flag",
        "codec",
        "twoStep 플래그 0x0200",
        0x0200,
        vec.get("two_step_flag"),
        vec.get("two_step_flag") == 0x0200 and F.FLAG_TWO_STEP == 0x0200,
    )
    sizes = vec.get("message_sizes", {})
    for name, want_size in EXPECTED_SIZES.items():
        _add(
            checks,
            f"codec_size_{name}",
            "codec",
            f"{name} 메시지 길이 {want_size}바이트",
            want_size,
            sizes.get(name),
            sizes.get(name) == want_size,
        )
    hexes = vec.get("hex", {})
    for name, want_hex in EXPECTED_HEX.items():
        _add(
            checks,
            f"codec_hex_{name}",
            "codec",
            f"{name} 고정 벡터 hex 일치",
            want_hex,
            hexes.get(name),
            hexes.get(name) == want_hex,
        )
    rt = vec.get("roundtrip", {})
    for name in EXPECTED_TYPES:
        _add(
            checks,
            f"codec_roundtrip_{name}",
            "codec",
            f"{name} 인코드→디코드 왕복 동일",
            True,
            rt.get(name),
            rt.get(name) is True,
        )
    _add(
        checks,
        "codec_overflow_raw",
        "codec",
        "보정 필드 64비트 랩 값(-2^63 근처)",
        EXPECTED_OVERFLOW_RAW,
        vec.get("overflow_raw"),
        vec.get("overflow_raw") == EXPECTED_OVERFLOW_RAW,
    )
    _add(
        checks,
        "codec_overflow_decoded_ns",
        "codec",
        "랩된 보정 필드 해석값 -1.407e14 ns",
        EXPECTED_OVERFLOW_NS,
        vec.get("overflow_decoded_ns"),
        vec.get("overflow_decoded_ns") == EXPECTED_OVERFLOW_NS,
    )
    _add(
        checks,
        "codec_overflow_detected",
        "codec",
        "랩된 보정 필드가 상한(1 ms) 초과로 탐지됨",
        True,
        vec.get("overflow_detected"),
        vec.get("overflow_detected") is True,
    )
    thr = vec.get("thresholds", {})
    for key, want_thr in THRESHOLD_CONTRACT.items():
        _add(
            checks,
            f"codec_threshold_{key}",
            "codec",
            f"감독 임계 {key} = {want_thr:g}",
            want_thr,
            thr.get(key),
            thr.get(key) == want_thr,
        )
    env = vec.get("environment", {})
    for key, want_env in ENV_CONTRACT.items():
        _add(
            checks,
            f"codec_env_{key}",
            "codec",
            f"합성 환경 상수 {key} = {want_env:g}",
            want_env,
            env.get(key),
            env.get(key) == want_env,
        )
    _add(
        checks,
        "codec_ports_4",
        "codec",
        "ECU 4대 이름과 순서",
        list(M.ECU_NAMES),
        vec.get("ports"),
        vec.get("ports") == list(M.ECU_NAMES) and len(M.ECU_NAMES) == 4,
    )
    _add(
        checks,
        "codec_fault_target",
        "codec",
        "결함 대상 ECU ECU2_ADAS",
        "ECU2_ADAS",
        vec.get("fault_target"),
        vec.get("fault_target") == "ECU2_ADAS",
    )
    _add(
        checks,
        "codec_ids",
        "codec",
        "GM·백업 GM·브리지 clockIdentity",
        "001B19FFFE000001/001B19FFFE000002/0080C2FFFE000010",
        f"{vec.get('primary_gm_id')}/{vec.get('backup_gm_id')}/"
        f"{vec.get('bridge_clock_id')}",
        vec.get("primary_gm_id") == "001B19FFFE000001"
        and vec.get("backup_gm_id") == "001B19FFFE000002"
        and vec.get("bridge_clock_id") == "0080C2FFFE000010",
    )


# ── 포트·코덱 동작 검사 ─────────────────────────────────────────────────────
def _unit_port(
    initial_offset_ns: int = 0, drift_ppm: float = 0.0
) -> GptpPort:
    """초점 검사용 포트 — 자동 Pdelay 틱을 끄고 경로 지연 500 ns 를 설정한다."""
    port = GptpPort(
        clock_id=M.ECU_CLOCK_IDS[0],
        initial_offset_ns=initial_offset_ns,
        drift_ppm=drift_ppm,
    )
    port._timers.clear()
    port.mean_path_delay_ns = LINK_DELAY_NS
    port.pdelay_valid = True
    port.gm_clock_id = M.PRIMARY_GM_ID
    return port


def _deliver_sync(
    port: GptpPort,
    t_sync: float,
    seq: int,
    *,
    follow: bool = True,
    origin_override: int | None = None,
    corr_fu_override: int | None = None,
    domain: int = 0,
    extra_ns: int = 0,
    gm_id: int = M.PRIMARY_GM_ID,
) -> None:
    residence = BRIDGE_RESIDENCE_NS
    corr_raw = ns_to_correction_raw(GM_BRIDGE_DELAY_NS + residence)
    origin = GM_EPOCH_NS + round(t_sync * 1_000_000.0)
    path_ms = (GM_BRIDGE_DELAY_NS + residence + LINK_DELAY_NS) / 1_000_000.0
    extra_ms = extra_ns / 1_000_000.0
    sync_msg = build_sync(
        sequence_id=seq,
        source_clock_id=gm_id,
        domain_number=domain,
        correction_raw=corr_raw,
    )
    port.deliver(sync_msg, t_sync + path_ms + extra_ms)
    if not follow:
        return
    follow_msg = build_follow_up(
        sequence_id=seq,
        source_clock_id=gm_id,
        origin_ns=origin if origin_override is None else origin_override,
        correction_raw=corr_raw if corr_fu_override is None else corr_fu_override,
        domain_number=domain,
    )
    port.deliver(
        follow_msg,
        t_sync + FOLLOW_UP_DELAY_MS + path_ms + extra_ms,
    )


def _codes(port: GptpPort) -> list[str]:
    return [d.code for d in port.detections]


def _lock(port: GptpPort) -> None:
    """t=125·250 ms 두 표본으로 포트를 잠근다."""
    _deliver_sync(port, 125.0, 0)
    _deliver_sync(port, 250.0, 1)


def _protocol_checks(checks: list[dict[str, Any]]) -> None:
    msgs = M._sample_messages()
    sync_raw = encode_message(msgs["sync"])
    bad = bytearray(sync_raw)
    bad[1] = 0x01
    _add(
        checks,
        "p_decode_bad_version",
        "protocol",
        "versionPTP 1 → DecodeError bad_version",
        "bad_version",
        _decode_reason(bytes(bad)),
        _decode_reason(bytes(bad)) == "bad_version",
    )
    bad_len = bytearray(sync_raw)
    bad_len[2:4] = (len(bad_len) + 1).to_bytes(2, "big")
    _add(
        checks,
        "p_decode_length_mismatch",
        "protocol",
        "messageLength 필드 불일치 → length_mismatch",
        "length_mismatch",
        _decode_reason(bytes(bad_len)),
        _decode_reason(bytes(bad_len)) == "length_mismatch",
    )
    bad_type = bytearray(sync_raw)
    bad_type[0] = (bad_type[0] & 0xF0) | 0x0F
    _add(
        checks,
        "p_decode_unknown_type",
        "protocol",
        "미정의 메시지 타입 0x0F → unknown_type",
        "unknown_type",
        _decode_reason(bytes(bad_type)),
        _decode_reason(bytes(bad_type)) == "unknown_type",
    )
    bad_body = bytearray(sync_raw) + b"\x00"
    bad_body[2:4] = len(bad_body).to_bytes(2, "big")
    _add(
        checks,
        "p_decode_body_len",
        "protocol",
        "Sync 본문 11바이트 → body_length_mismatch",
        "body_length_mismatch",
        _decode_reason(bytes(bad_body)),
        _decode_reason(bytes(bad_body)) == "body_length_mismatch",
    )
    _add(
        checks,
        "p_decode_truncated",
        "protocol",
        "20바이트 잘림 → truncated",
        "truncated",
        _decode_reason(sync_raw[:20]),
        _decode_reason(sync_raw[:20]) == "truncated",
    )
    neg = build_sync(
        sequence_id=1,
        source_clock_id=M.PRIMARY_GM_ID,
        correction_raw=ns_to_correction_raw(-1_500),
    )
    _add(
        checks,
        "p_correction_negative_roundtrip",
        "protocol",
        "음수 보정 필드(-1,500 ns) 왕복 일치",
        -1_500,
        correction_raw_to_ns(decode_message(encode_message(neg)).correction_raw),
        correction_raw_to_ns(decode_message(encode_message(neg)).correction_raw)
        == -1_500,
    )
    ts_ns = GM_EPOCH_NS + 123_456_789
    _add(
        checks,
        "p_timestamp_roundtrip",
        "protocol",
        "10바이트 타임스탬프 왕복 일치",
        ts_ns,
        bytes_to_timestamp(timestamp_to_bytes(ts_ns)),
        bytes_to_timestamp(timestamp_to_bytes(ts_ns)) == ts_ns,
    )
    pid = port_identity_to_bytes(M.ECU_CLOCK_IDS[2], 3)
    _add(
        checks,
        "p_port_identity_roundtrip",
        "protocol",
        "10바이트 PortIdentity 왕복 일치",
        (M.ECU_CLOCK_IDS[2], 3),
        bytes_to_port_identity(pid),
        bytes_to_port_identity(pid) == (M.ECU_CLOCK_IDS[2], 3),
    )
    _add(
        checks,
        "p_correction_overflow_boundary",
        "protocol",
        "보정 필드 상한 경계 — 1 ms 통과 · 1.5 ms 초과 · 랩 초과",
        "False/True/True",
        f"{correction_overflowed(ns_to_correction_raw(1_000_000))}/"
        f"{correction_overflowed(ns_to_correction_raw(1_500_000))}/"
        f"{correction_overflowed(M._Sim._wrapped_correction(1))}",
        not correction_overflowed(ns_to_correction_raw(1_000_000))
        and correction_overflowed(ns_to_correction_raw(1_500_000))
        and correction_overflowed(M._Sim._wrapped_correction(1)),
    )

    # 초기화·2표본 잠금
    p = _unit_port()
    _deliver_sync(p, 125.0, 0)
    one_acquiring = p.status is PortStatus.ACQUIRING
    _deliver_sync(p, 250.0, 1)
    _add(
        checks,
        "p_acquire_two_samples_lock",
        "protocol",
        "두 표본(125·250 ms)으로 잠금 — 첫 표본 ACQUIRING, 둘째 LOCKED",
        "ACQUIRING/LOCKED/0",
        f"{'ACQUIRING' if one_acquiring else p.status.value}/"
        f"{p.status.value}/{len(p.detections)}",
        one_acquiring
        and p.status is PortStatus.LOCKED
        and len(p.detections) == 0
        and p.local_offset_ns == 0,
    )
    p = _unit_port(initial_offset_ns=4_000_000, drift_ppm=20.0)
    _lock(p)
    _add(
        checks,
        "p_acquire_offset_and_drift",
        "protocol",
        "초기 오프셋 +4 ms·드리프트 +20 ppm → 두 표본 잠금·위상 0·보상 -20 ppm",
        "LOCKED/0/-20",
        f"{p.status.value}/{p.local_offset_ns}/{p.servo_freq_ppm:.3f}",
        p.status is PortStatus.LOCKED
        and abs(p.local_offset_ns) <= F.LOCK_BAND_NS
        and math.isclose(p.servo_freq_ppm, -20.0, abs_tol=0.5)
        and len(p.detections) == 0,
    )

    # 도메인 불일치
    p = _unit_port()
    _lock(p)
    wrong_domain = build_sync(
        sequence_id=2, source_clock_id=M.PRIMARY_GM_ID, domain_number=1
    )
    p.deliver(wrong_domain, 375.0)
    _add(
        checks,
        "p_domain_rejected",
        "protocol",
        "도메인 1 Sync → domain_id_mismatch 1회·폐기·상태 유지",
        "1/LOCKED/1",
        f"{len(_codes(p))}/{p.status.value}/{p.domain_mismatch_count}",
        _codes(p) == ["domain_id_mismatch"]
        and p.status is PortStatus.LOCKED
        and p.domain_mismatch_count == 1
        and p.pending_sync is None,
    )

    # 시퀀스 중복·건너뜀
    p = _unit_port()
    _lock(p)
    accepted_before = p.accepted_syncs
    _deliver_sync(p, 375.0, 1)
    _add(
        checks,
        "p_sequence_dup",
        "protocol",
        "같은 sequenceId(1) 재수신 → dup 탐지·폐기",
        "sequence_id_dup_or_skip/1/LOCKED",
        f"{_codes(p)}/{p.seq_dup_count}/{p.status.value}",
        _codes(p) == ["sequence_id_dup_or_skip"]
        and p.seq_dup_count == 1
        and p.seq_skip_count == 0
        and p.accepted_syncs == accepted_before,
    )
    p = _unit_port()
    _lock(p)
    _deliver_sync(p, 375.0, 3)
    _add(
        checks,
        "p_sequence_skip",
        "protocol",
        "sequenceId 1→3 건너뜀 → skip 탐지·기준 재설정",
        "sequence_id_dup_or_skip/1/1",
        f"{_codes(p)}/{p.seq_skip_count}/{p.accepted_syncs}",
        _codes(p) == ["sequence_id_dup_or_skip"]
        and p.seq_skip_count == 1
        and p.seq_dup_count == 0
        and p.accepted_syncs == 3,
    )

    # Follow_Up 유실 50 ms
    p = _unit_port()
    _lock(p)
    _deliver_sync(p, 375.0, 2, follow=False)
    p.advance(425.001)
    before = len(p.detections)
    p.advance(425.003)
    _add(
        checks,
        "p_followup_timeout_50ms",
        "protocol",
        "Sync 뒤 Follow_Up 없음 — 425.001 ms 무탐지, 425.003 ms followup_missing",
        "0/1/None",
        f"{before}/{len(_codes(p))}/{p.pending_sync is not None}",
        before == 0
        and _codes(p) == ["followup_missing"]
        and p.pending_sync is None,
    )

    # 보정 필드 오버플로
    p = _unit_port()
    _lock(p)
    wrapped = M._Sim._wrapped_correction(
        ns_to_correction_raw(GM_BRIDGE_DELAY_NS + BRIDGE_RESIDENCE_NS)
    )
    _deliver_sync(p, 375.0, 2, corr_fu_override=wrapped)
    _add(
        checks,
        "p_correction_overflow_rejected",
        "protocol",
        "Follow_Up 보정 필드 랩 → correction_field_overflow·표본 거부",
        "correction_field_overflow/1/0",
        f"{_codes(p)}/{p.correction_overflow_count}/{p.accepted_syncs}",
        _codes(p) == ["correction_field_overflow"]
        and p.correction_overflow_count == 1
        and p.accepted_syncs == 2,
    )

    # 타임스탬프 역전
    p = _unit_port()
    _lock(p)
    last_origin = p.last_origin_ns
    _deliver_sync(
        p,
        375.0,
        2,
        origin_override=(last_origin or 0) - 2_000_000,
    )
    _add(
        checks,
        "p_timestamp_inversion",
        "protocol",
        "Follow_Up 원점 시각 2 ms 뒤로 → timestamp_inversion·기준 유지",
        "timestamp_inversion/1/unchanged",
        f"{_codes(p)}/{p.inversion_count}/"
        f"{p.last_origin_ns == last_origin}",
        _codes(p) == ["timestamp_inversion"]
        and p.inversion_count == 1
        and p.last_origin_ns == last_origin,
    )

    # 스텝 점프 앞·뒤
    for direction, delta, want_code in (
        ("fwd", 5_000_000, "step_jump_forward"),
        ("bwd", -3_000_000, "step_jump_backward"),
    ):
        p = _unit_port()
        _lock(p)
        p.inject_step_ns(delta)
        _deliver_sync(p, 375.0, 2)
        _add(
            checks,
            f"p_step_{direction}",
            "protocol",
            f"로컬 시계 {delta:+d} ns 스텝 → {want_code}·되돌림·위상 0",
            f"{want_code}/1/0",
            f"{_codes(p)}/{p.step_rollbacks}/{p.local_offset_ns}",
            _codes(p) == [want_code]
            and p.step_rollbacks == 1
            and abs(p.local_offset_ns) <= F.LOCK_BAND_NS,
        )

    # 드리프트 초과
    p = _unit_port()
    _lock(p)
    p.inject_drift_extra_ppm(230.0)
    _deliver_sync(p, 375.0, 2)
    _deliver_sync(p, 500.0, 3)
    _add(
        checks,
        "p_drift_excess_compensated",
        "protocol",
        "드리프트 +230 ppm → clock_drift_excess 1회·주파수 보상·최종 위상 0",
        "clock_drift_excess/1/230/0",
        f"{_codes(p)}/{p.drift_excess_count}/"
        f"{abs(p.servo_freq_ppm + p.drift_ppm):.3f}/{p.local_offset_ns}",
        _codes(p) == ["clock_drift_excess"]
        and p.drift_excess_count == 2
        and abs(p.servo_freq_ppm + p.drift_ppm) < 5.0
        and abs(p.local_offset_ns) <= F.LOCK_BAND_NS,
    )

    # 비대칭 경로 지연
    p = _unit_port()
    _lock(p)
    _deliver_sync(p, 375.0, 2, extra_ns=4_000)
    first = list(_codes(p))
    offset_after_reject = p.local_offset_ns
    _deliver_sync(p, 500.0, 3)
    _add(
        checks,
        "p_asymmetric_rejected",
        "protocol",
        "Sync 경로 +4 µs 비대칭 → asymmetric_path_delay·거부·참 시계 유지",
        "asymmetric_path_delay/1/0",
        f"{first}/{p.asym_rejections}/{offset_after_reject}",
        first == ["asymmetric_path_delay"]
        and p.asym_rejections == 1
        and offset_after_reject == 0
        and len(_codes(p)) == 1
        and abs(p.local_offset_ns) <= F.LOCK_BAND_NS,
    )

    # Sync 타임아웃 1,000 ms
    p = _unit_port()
    _lock(p)
    last_sync_t = p.last_sync_t_ms or 0.0
    p.advance(last_sync_t + 999.9)
    before = len(p.detections)
    p.advance(last_sync_t + 1_000.0)
    after_timeout_status = p.status
    after_timeout_codes = list(_codes(p))
    _deliver_sync(p, 1_375.0, 2)
    _add(
        checks,
        "p_sync_timeout_1000ms",
        "protocol",
        "유효 Sync 1,000 ms 없음 → sync_timeout·HOLDOVER 뒤 다음 표본 재잠금",
        "0/1/sync_timeout/HOLDOVER/LOCKED",
        f"{before}/{len(after_timeout_codes)}/{after_timeout_codes}/"
        f"{after_timeout_status.value}/{p.status.value}",
        before == 0
        and after_timeout_codes == ["sync_timeout"]
        and after_timeout_status is PortStatus.HOLDOVER
        and p.status is PortStatus.LOCKED
        and abs(p.local_offset_ns) <= F.LOCK_BAND_NS,
    )

    # Pdelay 타임아웃·재시도 간격
    p2 = GptpPort(clock_id=M.ECU_CLOCK_IDS[0])
    p2.advance(10.0)
    req_actions = [a for a in p2.actions if a.kind.name == "SEND_PDELAY_REQ"]
    p2.advance(159.9)
    before = len(p2.detections)
    p2.advance(160.1)
    next_due = p2.next_timer()
    _add(
        checks,
        "p_pdelay_timeout_150ms_retry",
        "protocol",
        "Pdelay 응답 없음 — 159.9 ms 무탐지, 160.1 ms timeout, 100 ms 뒤 재시도 예약",
        "1/0/pdelay_timeout/260.0",
        f"{len(req_actions)}/{before}/{_codes(p2)}/{next_due:.1f}",
        len(req_actions) == 1
        and req_actions[0].sequence_id == 1
        and before == 0
        and _codes(p2) == ["pdelay_timeout"]
        and not p2.pdelay_valid
        and p2.pdelay_timeouts == 1
        and 259.9 <= next_due <= 260.2,
    )

    # 정상 Pdelay 왕복 (시뮬레이터 경유)
    sim = M._Sim(
        seed=M._trial_seed(M.BASE_SEED, 60, 0),
        key="normal_initial_lock_steady",
        inject=False,
    )
    end_ms = M._script(sim, "normal_initial_lock_steady", False)
    sim.run_until(end_ms)
    mean_delays = [port.mean_path_delay_ns for port in sim.ports]
    pdelay_ok = [port.pdelay_successes for port in sim.ports]
    _add(
        checks,
        "p_pdelay_normal_500ns",
        "protocol",
        "정상 Pdelay 왕복 — 4대 모두 평균 경로 지연 500 ns·성공 6회·타임아웃 0",
        "[500, 500, 500, 500]/[6, 6, 6, 6]/0",
        f"{mean_delays}/{pdelay_ok}/"
        f"{sum(port.pdelay_timeouts for port in sim.ports)}",
        mean_delays == [500, 500, 500, 500]
        and pdelay_ok == [6, 6, 6, 6]
        and sum(port.pdelay_timeouts for port in sim.ports) == 0
        and sum(len(port.detections) for port in sim.ports) == 0,
    )

    # GM 타임아웃·페일오버 한계·백업 인수
    p = _unit_port()
    ann = build_announce(
        sequence_id=0,
        source_clock_id=M.PRIMARY_GM_ID,
        grandmaster_clock_id=M.PRIMARY_GM_ID,
        origin_ns=GM_EPOCH_NS + 50_000_000,
    )
    p.deliver(ann, 50.15)
    _lock(p)
    p.advance(800.2)
    gm_lost_ok = p.gm_lost and not p.detections
    p.advance(1_050.2)
    failover_codes = list(_codes(p))
    backup = build_announce(
        sequence_id=1_000,
        source_clock_id=M.BACKUP_GM_ID,
        grandmaster_clock_id=M.BACKUP_GM_ID,
        priority1=140,
        origin_ns=GM_EPOCH_NS + 1_100_000_000,
    )
    p.deliver(backup, 1_100.0)
    _deliver_sync(p, 1_125.0, 0, gm_id=M.BACKUP_GM_ID)
    _deliver_sync(p, 1_250.0, 1, gm_id=M.BACKUP_GM_ID)
    _add(
        checks,
        "p_gm_failover_limit_1000ms",
        "protocol",
        (
            "Announce 상실 750 ms GM_LOST→1,000 ms gm_failover_slow→"
            "백업 Announce 인수·재잠금"
        ),
        "True/1/backup/LOCKED/0",
        f"{gm_lost_ok}/{failover_codes}/{p.gm_clock_id == M.BACKUP_GM_ID}/"
        f"{p.status.value}/{p.local_offset_ns}",
        gm_lost_ok
        and failover_codes == ["gm_failover_slow"]
        and p.gm_clock_id == M.BACKUP_GM_ID
        and p.status is PortStatus.LOCKED
        and abs(p.local_offset_ns) <= F.LOCK_BAND_NS,
    )


# ── 정상 블록 검사 ──────────────────────────────────────────────────────────
def _normal_checks(checks: list[dict[str, Any]], run: dict[str, Any]) -> None:
    normal = run.get("normal", {})
    _add(
        checks,
        "normal_trials_600",
        "normal",
        "정상 동기화 3갈래 × 200회 = 600회",
        600,
        normal.get("trials"),
        normal.get("trials") == 600,
    )
    _add(
        checks,
        "normal_zero_false_alarms",
        "normal",
        "정상 오탐 0/600 (0.0 %) · Wilson 95 % 상한 0.6362 %",
        "0/600 0.0 0.6362",
        f"{normal.get('false_alarms')}/{normal.get('trials')} "
        f"{normal.get('false_positive_rate_pct')} "
        f"{normal.get('wilson95_upper_pct')}",
        normal.get("false_alarms") == 0
        and normal.get("false_positive_rate_pct") == 0.0
        and normal.get("wilson95_upper_pct") == 0.6362,
    )
    _add(
        checks,
        "normal_all_ecus_locked",
        "normal",
        "정상 4대 ECU 모두 잠금 — 2,400/2,400",
        "2400/2400",
        f"{normal.get('ecus_locked')}/{normal.get('ecus_total')}",
        normal.get("ecus_locked") == 2_400
        and normal.get("ecus_total") == 2_400,
    )
    _add(
        checks,
        "normal_final_offset_zero",
        "normal",
        "정상 최종 |오프셋| 최대 0 ns",
        0,
        normal.get("max_abs_final_offset_ns"),
        normal.get("max_abs_final_offset_ns") == 0,
    )
    _add(
        checks,
        "normal_pdelay_successes",
        "normal",
        "정상 Pdelay 성공 14,400회(4대 × 6회 × 600시행)",
        14_400,
        normal.get("pdelay_successes"),
        normal.get("pdelay_successes") == 14_400,
    )
    _add(
        checks,
        "normal_accepted_syncs",
        "normal",
        "정상 수용 Sync 52,000개",
        52_000,
        normal.get("accepted_syncs"),
        normal.get("accepted_syncs") == 52_000,
    )
    lock_time = normal.get("lock_time_max_ms")
    _add(
        checks,
        "normal_lock_time_max",
        "normal",
        "정상 잠금 최대 시각 1,850.2025 ms(백업 인수 1,600 + 두 표본)",
        1_850.2025,
        lock_time,
        lock_time is not None
        and math.isclose(float(lock_time), 1_850.2025, abs_tol=0.001),
    )
    suites = normal.get("suites", {})
    for suite in M.NORMAL_SUITES:
        row = suites.get(suite, {})
        _add(
            checks,
            f"normal_{suite}_trials",
            "normal",
            f"{suite} 시행 200 · 오탐 0",
            "200/0",
            f"{row.get('trials')}/{row.get('false_alarms')}",
            row.get("trials") == 200 and row.get("false_alarms") == 0,
        )
        _add(
            checks,
            f"normal_{suite}_locked",
            "normal",
            f"{suite} 4대 ECU 잠금 800/800 · 최종 오프셋 0",
            "800/800/0",
            f"{row.get('ecus_locked')}/{row.get('ecus_total')}/"
            f"{row.get('max_abs_final_offset_ns')}",
            row.get("ecus_locked") == 800
            and row.get("ecus_total") == 800
            and row.get("max_abs_final_offset_ns") == 0,
        )
        want_lock = NORMAL_LOCK_TIME[suite]
        got_lock = row.get("lock_time_max_ms")
        _add(
            checks,
            f"normal_{suite}_lock_time",
            "normal",
            f"{suite} 잠금 최대 시각 {want_lock} ms",
            want_lock,
            got_lock,
            got_lock is not None
            and math.isclose(float(got_lock), want_lock, abs_tol=0.001),
        )
        want_accepted = NORMAL_ACCEPTED_SYNCS[suite]
        _add(
            checks,
            f"normal_{suite}_accepted",
            "normal",
            f"{suite} 수용 Sync {want_accepted:,}개",
            want_accepted,
            row.get("accepted_syncs"),
            row.get("accepted_syncs") == want_accepted,
        )
        _add(
            checks,
            f"normal_{suite}_pdelay",
            "normal",
            f"{suite} Pdelay 성공 4,800회",
            4_800,
            row.get("pdelay_successes"),
            row.get("pdelay_successes") == 4_800,
        )
        if suite == "normal_fast_gm_failover":
            _add(
                checks,
                "normal_fast_failover_backup_all",
                "normal",
                "빠른 GM 페일오버에서 200시행 모두 백업 GM 인수",
                200,
                row.get("backup_adopted_all"),
                row.get("backup_adopted_all") == 200,
            )


# ── 시나리오 검사 ──────────────────────────────────────────────────────────
def _scenario_checks(checks: list[dict[str, Any]], run: dict[str, Any]) -> None:
    scenarios = run.get("scenarios", {})
    for spec in M.SCENARIOS:
        scn = scenarios.get(spec.key, {})
        contract = SCENARIO_CONTRACT[spec.key]
        detected_want = 200 if spec.detection == "detected" else 0
        recovered_want = 200 if spec.detection == "detected" else 0
        _add(
            checks,
            f"scn_{spec.key}_detected",
            "scenario",
            f"{spec.key} 탐지 {detected_want}/200",
            detected_want,
            scn.get("detected"),
            scn.get("trials") == 200
            and scn.get("detected") == detected_want,
        )
        _add(
            checks,
            f"scn_{spec.key}_recovered",
            "scenario",
            f"{spec.key} 안전 복구 {recovered_want}/200",
            recovered_want,
            scn.get("recovered"),
            scn.get("recovered") == recovered_want,
        )
        reasons = scn.get("reason_counts", {})
        if spec.detection == "detected":
            want_reason = contract["reason"]
            want_count = contract["reason_count"]
            _add(
                checks,
                f"scn_{spec.key}_reason",
                "scenario",
                f"{spec.key} 탐지 사유 {want_reason}만 {want_count}회",
                f"{want_reason}:{want_count}",
                reasons,
                reasons == {want_reason: want_count},
            )
            lat = scn.get("latency_ms") or {}
            med = lat.get("median")
            lo, hi = contract["window"]
            _add(
                checks,
                f"scn_{spec.key}_latency_median",
                "scenario",
                f"{spec.key} 지연 중앙 {contract['median']} ms",
                contract["median"],
                med,
                med is not None
                and math.isclose(float(med), contract["median"], abs_tol=0.001),
            )
            _add(
                checks,
                f"scn_{spec.key}_latency_window",
                "scenario",
                f"{spec.key} 지연 min~max가 창 {lo}~{hi} ms 안",
                f"{lo}~{hi}",
                f"{lat.get('min')}~{lat.get('max')}",
                lat.get("min") is not None
                and lat.get("max") is not None
                and lo <= float(lat["min"]) <= hi
                and lo <= float(lat["max"]) <= hi,
            )
        else:
            _add(
                checks,
                f"scn_{spec.key}_reason",
                "scenario",
                f"{spec.key} 의도된 한계 — 탐지 사유 없음",
                {},
                reasons,
                reasons == {} and scn.get("latency_ms") is None,
            )
        off = scn.get("final_offset_ns", {})
        lo_off, hi_off = contract["offset_range"]
        _add(
            checks,
            f"scn_{spec.key}_final_offset",
            "scenario",
            f"{spec.key} 최종 오프셋 범위 {lo_off}~{hi_off} ns",
            f"{lo_off}~{hi_off}",
            f"{off.get('min')}~{off.get('max')}",
            off.get("min") is not None
            and off.get("max") is not None
            and lo_off <= int(off["min"]) <= hi_off
            and lo_off <= int(off["max"]) <= hi_off,
        )
        _add(
            checks,
            f"scn_{spec.key}_final_locked",
            "scenario",
            f"{spec.key} 최종 상태 200회 모두 LOCKED",
            {"LOCKED": 200},
            scn.get("final_status_counts"),
            scn.get("final_status_counts") == {"LOCKED": 200},
        )
        _add(
            checks,
            f"scn_{spec.key}_other_ecus",
            "scenario",
            f"{spec.key} 다른 ECU 3대 정상(탐지 0) 200/200",
            200,
            scn.get("other_ecus_clean"),
            scn.get("other_ecus_clean") == 200,
        )
        _add(
            checks,
            f"scn_{spec.key}_control",
            "scenario",
            f"{spec.key} 같은 시드 정상 대조 오탐 0/200 · 최종 LOCKED",
            "0/200 LOCKED",
            f"{scn.get('control_false_alarms')}/{scn.get('control_trials')} "
            f"{scn.get('control_final_state_counts')}",
            scn.get("control_false_alarms") == 0
            and scn.get("control_trials") == 200
            and scn.get("control_final_state_counts") == {"LOCKED": 200},
        )
        if spec.key == "sequence_id_dup_or_skip":
            _add(
                checks,
                "scn_sequence_dup_100",
                "scenario",
                "시퀀스 중복 100회 모두 dup 탐지",
                100,
                scn.get("dup_ok"),
                scn.get("dup_ok") == 100,
            )
            _add(
                checks,
                "scn_sequence_skip_100",
                "scenario",
                "시퀀스 건너뜀 100회 모두 skip 탐지",
                100,
                scn.get("skip_ok"),
                scn.get("skip_ok") == 100,
            )


# ── 전체 계약·재현 ──────────────────────────────────────────────────────────
def _contract_checks(checks: list[dict[str, Any]], run: dict[str, Any]) -> None:
    cfg = run.get("config", {})
    _add(
        checks,
        "contract_base_seed",
        "contract",
        "고정 시드 20261231",
        M.BASE_SEED,
        cfg.get("base_seed"),
        cfg.get("base_seed") == M.BASE_SEED,
    )
    _add(
        checks,
        "contract_scenario_order_13",
        "contract",
        "시나리오 13개 순서(결함 12 + 한계 1)",
        [s.key for s in M.SCENARIOS],
        run.get("scenario_order"),
        run.get("scenario_order") == [s.key for s in M.SCENARIOS]
        and len(run.get("scenario_order", [])) == 13,
    )
    _add(
        checks,
        "contract_fault_kinds_13",
        "contract",
        "결함 종류 13가지(탐지 사유 기준 12 + 비대칭 한계 1)",
        13,
        run.get("fault_kind_count"),
        run.get("fault_kind_count") == 13,
    )
    tot = run.get("totals", {})
    _add(
        checks,
        "contract_totals_detected",
        "contract",
        "결함 12종 × 200회 = 탐지 2,400/2,400 (100.0 %)",
        "2400/2400 100.0",
        f"{tot.get('detected')}/{tot.get('target_trials')} "
        f"{tot.get('detection_rate_pct')}",
        tot.get("detected") == 2_400
        and tot.get("target_trials") == 2_400
        and tot.get("detection_rate_pct") == 100.0,
    )
    _add(
        checks,
        "contract_totals_recovered",
        "contract",
        "안전 복구 2,400/2,400 (100.0 %)",
        "2400/2400 100.0",
        f"{tot.get('recovered')}/{tot.get('target_trials')} "
        f"{tot.get('recovery_rate_pct')}",
        tot.get("recovered") == 2_400
        and tot.get("recovery_rate_pct") == 100.0,
    )
    _add(
        checks,
        "contract_limitation",
        "contract",
        "의도된 한계 1종(standing_asymmetry_600ns_unseen) 탐지 0/200",
        "0/200",
        f"{tot.get('limitation_detected')}/{tot.get('limitation_trials')}",
        tot.get("limitation_scenarios") == 1
        and tot.get("limitation_keys") == ["standing_asymmetry_600ns_unseen"]
        and tot.get("limitation_detected") == 0
        and tot.get("limitation_trials") == 200,
    )
    _add(
        checks,
        "contract_control_0_of_2600",
        "contract",
        "같은 시드 정상 대조 오탐 0/2,600",
        "0/2600",
        f"{tot.get('control_false_alarms')}/{tot.get('control_trials')}",
        tot.get("control_false_alarms") == 0
        and tot.get("control_trials") == 2_600,
    )
    _add(
        checks,
        "contract_normal_totals",
        "contract",
        "정상 3갈래 × 200회 · 오탐 0/600",
        "0/600",
        f"{tot.get('normal_false_alarms')}/{tot.get('normal_trials')}",
        tot.get("normal_trials") == 600
        and tot.get("normal_false_alarms") == 0,
    )
    catalog = run.get("signal_catalog", [])
    _add(
        checks,
        "contract_signal_catalog",
        "contract",
        "탐지 사유 카탈로그 12개 · 사유 코드와 일치 · 의미 전부 비어 있지 않음",
        12,
        len(catalog),
        len(catalog) == 12
        and [row["reason"] for row in catalog] == list(F.FAULT_REASONS)
        and all(row["meaning"] for row in catalog),
    )
    _add(
        checks,
        "contract_stdlib_only",
        "contract",
        "표준 라이브러리만 사용(stdlib_only true) · 실행 60초 이내",
        "True / <60 s",
        f"{run.get('environment', {}).get('stdlib_only')} / "
        f"{run.get('runtime_sec')} s",
        run.get("environment", {}).get("stdlib_only") is True
        and float(run.get("runtime_sec", 999)) < 60.0,
    )
    _add(
        checks,
        "contract_title",
        "contract",
        "제목 차량 SW QA #7",
        "차량 SW QA #7",
        run.get("title"),
        str(run.get("title", "")).startswith("차량 SW QA #7"),
    )
    _add(
        checks,
        "contract_experiment",
        "contract",
        "experiment vehicle_sw/time_sync_gptp",
        "vehicle_sw/time_sync_gptp",
        run.get("experiment"),
        run.get("experiment") == "vehicle_sw/time_sync_gptp",
    )


def _replay_check(checks: list[dict[str, Any]], run: dict[str, Any]) -> None:
    base_seed = int(run.get("config", {}).get("base_seed", M.BASE_SEED))
    seed = M._trial_seed(base_seed, 2, 0)  # sync_timeout
    out = M.run_trial("sync_timeout", seed, inject=True)
    stored = run.get("scenarios", {}).get("sync_timeout", {})
    _add(
        checks,
        "replay_sync_timeout",
        "replay",
        "같은 시드 재실행 → 탐지·복구·지연 일치",
        "True/True/875.002",
        f"{out.detected}/{out.recovered}/{out.latency_ms}",
        out.detected
        and out.recovered
        and out.latency_ms == SCENARIO_CONTRACT["sync_timeout"]["median"]
        and stored.get("detected") == 200,
    )
    seed2 = M._trial_seed(base_seed, 13, 1)  # sequence skip
    out2 = M.run_trial(
        "sequence_id_dup_or_skip", seed2, inject=True, subtype="skip"
    )
    _add(
        checks,
        "replay_sequence_skip",
        "replay",
        "같은 시드 건너뜀 재실행 → 탐지·복구·skip 카운트 일치",
        "True/True/1",
        f"{out2.detected}/{out2.recovered}/{out2.checks.get('one_skip')}",
        out2.detected
        and out2.recovered
        and out2.checks.get("one_skip") is True,
    )


def evaluate(run: dict[str, Any]) -> list[dict[str, Any]]:
    """run.json payload → 검사 목록."""
    checks: list[dict[str, Any]] = []
    _codec_checks(checks, run)
    _protocol_checks(checks)
    _normal_checks(checks, run)
    _scenario_checks(checks, run)
    _contract_checks(checks, run)
    _replay_check(checks, run)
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
        "### 차량 SW QA #7 — 가상 차량 gPTP 시간 동기화 결함 주입 게이트 — "
        f"{summary['verdict']} ({summary['passed']}/{summary['total']})",
        "",
        "| 시나리오 | 탐지 | 복구 | 지연 중앙 ms (min~max) | 탐지 사유 | 최종 상태 | "
        "대조 오탐 |",
        "|---|---|---|---|---|---|---|",
    ]
    for key in gate["scenario_order"]:
        scn = gate["scenarios"][key]
        lat = scn["latency_ms"]
        lat_text = (
            f"{lat['median']} ({lat['min']}~{lat['max']})"
            if lat is not None
            else "검출 없음(한계)"
        )
        final = "/".join(
            f"{k} {v}" for k, v in scn["final_status_counts"].items()
        )
        reasons = (
            ", ".join(f"{k} {v}" for k, v in scn["reason_counts"].items())
            or "—"
        )
        lines.append(
            f"| {key} | {scn['detected']}/{scn['trials']} "
            f"| {scn['recovered']}/{scn['trials']} | {lat_text} | {reasons} "
            f"| {final} | {scn['control_false_alarms']}/{scn['control_trials']} |"
        )
    normal = gate["normal"]
    lines.append("")
    lines.append(
        f"- 정상 3갈래 × 200회: 오탐 {normal['false_alarms']}/{normal['trials']} "
        f"({normal['false_positive_rate_pct']} %, Wilson 상한 "
        f"{normal['wilson95_upper_pct']} %) · ECU 잠금 "
        f"{normal['ecus_locked']}/{normal['ecus_total']} · Pdelay 성공 "
        f"{normal['pdelay_successes']}"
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
        description="차량 SW QA #7 gPTP 시간 동기화 게이트"
    )
    parser.add_argument("--json", type=Path, default=DEFAULT_JSON)
    parser.add_argument("--gate-json", type=Path, default=DEFAULT_GATE_JSON)
    parser.add_argument("--txt", type=Path, default=DEFAULT_TXT)
    parser.add_argument("--from-json", type=Path, help="저장된 run.json 으로 재채점")
    parser.add_argument(
        "--normal-trials", type=int, default=M.DEFAULT_NORMAL_TRIALS
    )
    parser.add_argument(
        "--fault-trials", type=int, default=M.DEFAULT_FAULT_TRIALS
    )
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
        "experiment": "vehicle_sw/time_sync_gptp",
        "title": "차량 SW QA #7: 가상 차량 gPTP 시간 동기화 결함 주입",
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
