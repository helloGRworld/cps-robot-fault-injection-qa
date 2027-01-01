"""차량 SW QA #31 — CAN FD 프레임 감독 모델·시뮬레이션·게이트 단위 테스트.

지키는 것:
  · DLC→길이 표 · CRC-17/21 다항식 · 초기값 · 꼬리 비트 · 메시지 4종 설정
  · 공개 참조 벡터(ID 0x5AA · 8바이트 0xFF · BRS=1 → CRC-17 0x6BD · 스터프 12 ·
    스터프 카운트 비트 1100 · 스터프 포함 98비트)
  · 인코드→파스 왕복 — CRC·스터프·고정 스터프·패딩·롤링 카운터·프레임 시간
  · 감독기 검사 사유 — CRC·스터프·고정 스터프·스터프 카운트/패리티·ESI(오류 카운터
    거울)·BRS·DLC·패딩·카운터·시간 예산
  · 시나리오 15종 + 한계 1종 탐지/미탐지 · 같은 시드 대조 · 결정론
  · 기록된 실행(run.json 있으면) 게이트 493/493 GREEN · 수치를 망가뜨리면 RED
"""

from __future__ import annotations

import copy
import json
import sys
from pathlib import Path
from typing import Any

import pytest

try:  # 저장소 안에서 패키지로 불릴 때
    from experiments.vehicle_sw.canfd_supervision import canfd_frame_model as M
    from experiments.vehicle_sw.canfd_supervision import canfd_frame_sim as S
    from experiments.vehicle_sw.canfd_supervision import gate_canfd31 as G
except ImportError:  # 저장소 루트가 sys.path 에 없을 때
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
    from experiments.vehicle_sw.canfd_supervision import canfd_frame_model as M  # type: ignore
    from experiments.vehicle_sw.canfd_supervision import canfd_frame_sim as S  # type: ignore
    from experiments.vehicle_sw.canfd_supervision import gate_canfd31 as G  # type: ignore

ROOT = Path(__file__).resolve().parents[2]
SPECS = {spec.key: spec for spec in S.SCENARIOS}
LIMIT = S.LIMIT_SPECS[0]
CFG = M.MESSAGE_BY_ID


def _run_json() -> dict[str, Any]:
    cand = ROOT / "reports/vehicle-sw-canfd31/run.json"
    if not cand.exists():
        pytest.skip("run.json 없음 — canfd_frame_sim.py --json 으로 먼저 돌린다")
    return json.loads(cand.read_text(encoding="utf-8"))


def _payload(can_id: int, seed: int = 7) -> list[int]:
    cfg = CFG[can_id]
    return [(seed * 31 + k * 17) & 0xFF for k in range(cfg.payload_len)]


# ────────────────────────────── A. 상수 · 설정 ──────────────────────────────
def test_dlc_table_and_polys() -> None:
    assert M.DLC_TO_LEN == (0, 1, 2, 3, 4, 5, 6, 7, 8, 12, 16, 20, 24, 32, 48, 64)
    assert M.CRC_POLY[17] == 0x1685B and M.CRC_POLY[21] == 0x102899
    assert M.CRC_INIT[17] == 0x10000 and M.CRC_INIT[21] == 0x100000
    assert M.PAD_BYTE == 0xAA
    assert M.NOMINAL_BIT_US == 2.0 and M.DATA_BIT_US == 0.5
    assert M.TAIL_BITS == (1, 0, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1)
    assert M.ERROR_PASSIVE_TEC == 127 and M.TEC_STEP_UP == 8


def test_messages_cover_crc_and_padding_boundaries() -> None:
    assert [c.can_id for c in M.MESSAGES] == [0x210, 0x221, 0x232, 0x243]
    c210, c221, c232, c243 = M.MESSAGES
    assert (c210.dlc, c210.brs, c210.crc_width) == (8, 0, 17)
    assert (c221.dlc, c221.brs, c221.crc_width) == (10, 1, 17)
    assert M.DLC_TO_LEN[c221.dlc] == 16 and c221.payload_len == 13
    assert (c232.dlc, c232.brs, c232.crc_width) == (12, 1, 21)
    assert M.DLC_TO_LEN[c232.dlc] == 24 and c232.payload_len == 24
    assert (c243.dlc, c243.brs, c243.crc_width) == (13, 1, 21)
    assert M.DLC_TO_LEN[c243.dlc] == 32 and c243.payload_len == 30
    assert [c.node for c in M.MESSAGES] == ["A", "A", "B", "B"]
    assert c210.max_frame_us == 400.0 and c243.max_frame_us == 300.0


def test_scenario_table_and_priority() -> None:
    assert len(S.SCENARIOS) == 15 and len(S.LIMIT_SPECS) == 1
    assert S.LIMIT_SPECS[0].is_limit is True
    primaries = [spec.expect_primary for spec in S.SCENARIOS]
    assert all(p in M.REASON_PRIORITY for p in primaries)
    assert len(set(primaries)) >= 9
    assert M.REASON_PRIORITY[0] == "STUFF_ERROR"
    assert M.REASON_PRIORITY[-1] == "UNKNOWN_ID"
    assert "CRC_MISMATCH" in M.BUS_ERROR_REASONS
    assert "BRS_MISMATCH" not in M.BUS_ERROR_REASONS
    assert S.FAULT_START_TICK == 6 and S.FAULT_END_TICK == 17
    assert S.RESET_TICK == 18 and S.LATCH_MS == 300.0
    assert S.FAULT_START_MS == 600
    assert set(S.NORMAL_BRANCHES) == {
        "full_cycle", "crc17_boundary", "crc21_padding"
    }


# ────────────────────────────── B. CRC · 스터프 ──────────────────────────────
def test_external_reference_vector_crc17() -> None:
    cfg = M.MessageConfig("EXT", 0x5AA, "A", 10, (0,), 8, 8, 1, 17, 400.0)
    bits = M.encode_frame(cfg, [0xFF] * 8, esi=0)
    parsed = M.parse_frame(bits)
    assert parsed.crc_received == 0x6BD
    assert parsed.stuff_count_actual == 12
    assert "".join(str(b) for b in M.stuff_count_bits(12)) == "1100"
    header = M.logical_header(0x5AA, 1, 0, 8)
    stuffed, _ = M.stuff_bits(header + M.bytes_to_bits([0xFF] * 8))
    assert len(stuffed) == 98
    assert parsed.bit_count == 138
    assert parsed.crc_ok and parsed.stuff_ok and parsed.form_ok
    assert parsed.stuff_count_ok and parsed.parity_ok and parsed.fsb_ok


def test_gray_and_stuff_count_parity() -> None:
    assert [M.gray_encode3(v) for v in range(8)] == [
        0, 1, 3, 2, 6, 7, 5, 4
    ]
    for value in range(8):
        assert M.gray_decode3(M.gray_encode3(value)) == value
        bits = M.stuff_count_bits(value)
        assert len(bits) == 4 and sum(bits) % 2 == 0
    flipped = M.stuff_count_bits(1, parity_flip=True)
    assert sum(flipped) % 2 == 1
    delta = M.stuff_count_bits(3, delta=1)
    assert M.gray_decode3((delta[0] << 2) | (delta[1] << 1) | delta[2]) == 4


def test_stuff_bits_rule_and_positions() -> None:
    stuffed, positions = M.stuff_bits([1, 1, 1, 1, 1, 0])
    assert stuffed == [1, 1, 1, 1, 1, 0, 0]
    assert positions == [5]
    stuffed2, positions2 = M.stuff_bits([0] * 11)
    assert len(positions2) == 2
    for pos in positions2:
        assert stuffed2[pos] == 1
    for i in range(len(stuffed2) - 1):
        run = 1
        j = i
        while j + 1 < len(stuffed2) and stuffed2[j + 1] == stuffed2[j]:
            run += 1
            j += 1
        assert run <= 5


def test_crc_width_selection_and_single_flip_sensitivity() -> None:
    p221 = M.parse_frame(M.encode_frame(CFG[0x221], _payload(0x221)))
    p232 = M.parse_frame(M.encode_frame(CFG[0x232], _payload(0x232)))
    assert p221.crc_width == 17 and p232.crc_width == 21
    assert p221.crc_received == p221.crc_calc
    assert p232.crc_received == p232.crc_calc
    base = M.encode_frame(CFG[0x221], _payload(0x221))
    for idx in (0, 5, 20, 40):
        flipped = list(base)
        flipped[idx] ^= 1
        parsed = M.parse_frame(flipped)
        assert not (parsed.crc_ok and parsed.stuff_ok and parsed.form_ok)


# ────────────────────────────── C. 인코드 → 파스 ──────────────────────────────
def test_roundtrip_all_messages() -> None:
    for cfg in M.MESSAGES:
        payload = _payload(cfg.can_id)
        bits = M.encode_frame(cfg, payload, esi=0)
        parsed = M.parse_frame(bits)
        assert parsed.can_id == cfg.can_id
        assert parsed.brs == cfg.brs and parsed.esi == 0
        assert parsed.dlc == cfg.dlc
        assert len(parsed.data) == M.DLC_TO_LEN[cfg.dlc]
        assert parsed.crc_width == cfg.crc_width
        assert parsed.data[: cfg.payload_len] == bytes(payload)
        assert all(b == M.PAD_BYTE for b in parsed.data[cfg.payload_len :])
        assert parsed.crc_received == parsed.crc_calc
        assert parsed.stuff_count_field == parsed.stuff_count_actual % 8
        assert parsed.stuff_ok and parsed.form_ok and parsed.fsb_ok
        assert parsed.crc_ok and parsed.stuff_count_ok and parsed.parity_ok
        assert parsed.duration_us <= cfg.max_frame_us


def test_fixed_stuff_bit_count_and_complement() -> None:
    for cfg in M.MESSAGES:
        bits = M.encode_frame(cfg, _payload(cfg.can_id))
        # 고정 스터프 비트 수 = 시작 1개 + ceil(width/4)개
        expected = 1 + (cfg.crc_width + 3) // 4
        assert expected == (6 if cfg.crc_width == 17 else 7)
        assert M.parse_frame(bits).fsb_ok
        header = M.logical_header(cfg.can_id, cfg.brs, 0, cfg.dlc)
        data = _payload(cfg.can_id)
        n = M.DLC_TO_LEN[cfg.dlc]
        full = list(data) + [M.PAD_BYTE] * (n - len(data))
        stuffed, _ = M.stuff_bits(header + M.bytes_to_bits(full))
        pos = len(stuffed) + 4
        assert bits[pos] == 1 - bits[pos - 1]  # 첫 고정 스터프
        count = 1
        for k in range(1, cfg.crc_width + 1):
            pos += 1  # CRC 비트
            if k % 4 == 0 or k == cfg.crc_width:
                pos += 1  # 고정 스터프
                assert bits[pos] == 1 - bits[pos - 1]
                count += 1
        assert count == expected
        assert list(bits[pos + 1 :]) == list(M.TAIL_BITS)


def test_frame_durations_and_brs_effect() -> None:
    durs = {}
    for cfg in M.MESSAGES:
        parsed = M.parse_frame(M.encode_frame(cfg, _payload(cfg.can_id)))
        durs[cfg.can_id] = parsed.duration_us
    assert durs[0x210] == 260.0
    assert 100.0 < durs[0x221] < durs[0x232] < durs[0x243] < 300.0
    slow = M.parse_frame(
        M.encode_frame(CFG[0x243], _payload(0x243), brs=0)
    )
    assert slow.duration_us > CFG[0x243].max_frame_us
    assert slow.duration_us == round(slow.bit_count * M.NOMINAL_BIT_US, 3)
    fast = M.parse_frame(M.encode_frame(CFG[0x243], _payload(0x243), brs=1))
    assert fast.duration_us < slow.duration_us


def test_payload_short_fills_padding_and_counter() -> None:
    payload = M.make_payload(0x221, 0xFE, _payload(0x221))
    assert payload[0] == 0xFE
    parsed = M.parse_frame(M.encode_frame(CFG[0x221], payload))
    assert parsed.data[0] == 0xFE
    assert list(parsed.data[13:]) == [0xAA, 0xAA, 0xAA]


# ────────────────────────────── D. 감독기 검사 ──────────────────────────────
def _check(bits: tuple[int, ...]) -> M.FrameCheck:
    sup = M.FrameSupervisor()
    return sup.check(bits, 0.0)


def test_supervisor_clean_and_reason_priority() -> None:
    for cfg in M.MESSAGES:
        chk = _check(M.encode_frame(cfg, _payload(cfg.can_id)))
        assert chk.ok and chk.primary == "" and chk.reasons == ()
        assert not chk.bus_error


def test_supervisor_crc_and_stuff_faults() -> None:
    crc_bad = _check(
        M.encode_frame(CFG[0x221], _payload(0x221), crc_flip_index=5)
    )
    assert crc_bad.primary == "CRC_MISMATCH" and crc_bad.bus_error
    poly_bad = _check(
        M.encode_frame(
            CFG[0x232], _payload(0x232), crc_poly=M.CRC_POLY[17]
        )
    )
    assert poly_bad.primary == "CRC_MISMATCH"
    width_bad = _check(
        M.encode_frame(CFG[0x232], _payload(0x232), crc_width=17)
    )
    assert width_bad.primary == "FORM_ERROR"
    assert "CRC_MISMATCH" in width_bad.reasons
    stuff_bad = _check(
        M.encode_frame(CFG[0x243], _payload(0x243), stuff_flip_index=0)
    )
    assert stuff_bad.primary == "STUFF_ERROR"
    fsb_bad = _check(
        M.encode_frame(CFG[0x221], _payload(0x221), fixed_stuff_flip_index=2)
    )
    assert fsb_bad.primary == "FIXED_STUFF_ERROR"


def test_supervisor_stuff_count_faults() -> None:
    off = _check(
        M.encode_frame(CFG[0x221], _payload(0x221), stuff_count_delta=1)
    )
    assert off.reasons == ("STUFF_COUNT_MISMATCH",) and off.bus_error
    parity = _check(
        M.encode_frame(CFG[0x232], _payload(0x232), parity_flip=True)
    )
    assert parity.primary == "STUFF_PARITY_ERROR"
    assert parity.reasons == ("STUFF_PARITY_ERROR", "STUFF_COUNT_MISMATCH")


def test_supervisor_control_faults_brs_esi() -> None:
    brs_lost = _check(M.encode_frame(CFG[0x243], _payload(0x243), brs=0))
    assert brs_lost.primary == "BRS_MISMATCH"
    assert brs_lost.reasons == ("BRS_MISMATCH", "FRAME_TOO_LONG")
    brs_unexp = _check(M.encode_frame(CFG[0x210], _payload(0x210), brs=1))
    assert brs_unexp.reasons == ("BRS_MISMATCH",)
    assert brs_unexp.duration_us < 260.0
    esi_false = _check(M.encode_frame(CFG[0x210], _payload(0x210), esi=1))
    assert esi_false.reasons == ("ESI_MISMATCH",)
    assert not esi_false.bus_error


def test_supervisor_tec_mirror_and_esi_passive() -> None:
    sup = M.FrameSupervisor()
    cfg = CFG[0x232]
    payload = _payload(0x232)
    bad = M.encode_frame(cfg, payload, crc_flip_index=3)
    for _ in range(16):
        chk = sup.check(bad, 0.0)
        assert chk.bus_error
    assert sup.tec["B"] == 128
    clean_no_esi = M.encode_frame(cfg, payload, esi=0)
    chk = sup.check(clean_no_esi, 0.0)
    assert chk.primary == "ESI_MISMATCH"
    assert sup.tec["B"] == 127
    clean_esi = M.encode_frame(cfg, payload, esi=1)
    chk2 = sup.check(clean_esi, 0.0)
    assert chk2.ok is False or chk2.reasons == ("COUNTER_ERROR",)
    assert sup.tec["B"] == 126
    sup.reset_tec()
    assert sup.tec["B"] == 0


def test_supervisor_length_padding_counter_faults() -> None:
    payload = _payload(0x243)
    under = _check(M.encode_frame(CFG[0x243], payload, dlc=12))
    assert under.reasons == ("DLC_MISMATCH",)
    assert under.data_len == 24
    pad = _check(M.encode_frame(CFG[0x221], _payload(0x221), pad_byte=0))
    assert pad.reasons == ("PADDING_ERROR",)
    sup = M.FrameSupervisor()
    cfg = CFG[0x232]
    pl = _payload(0x232)
    assert sup.check(M.encode_frame(cfg, M.make_payload(0x232, 10, pl)), 0.0).ok
    frozen = M.make_payload(0x232, 10, pl)
    chk = sup.check(M.encode_frame(cfg, frozen), 0.0)
    assert chk.reasons == ("COUNTER_ERROR",)
    chk2 = sup.check(M.encode_frame(cfg, M.make_payload(0x232, 11, pl)), 0.0)
    assert chk2.ok


def test_stuff_count_uses_stuffed_bits_in_crc() -> None:
    cfg = CFG[0x221]
    payload = _payload(0x221)
    bits = M.encode_frame(cfg, payload)
    parsed = M.parse_frame(bits)
    header = M.logical_header(cfg.can_id, cfg.brs, 0, cfg.dlc)
    data = list(payload) + [M.PAD_BYTE] * 3
    stuffed, positions = M.stuff_bits(header + M.bytes_to_bits(data))
    sc = M.stuff_count_bits(len(positions))
    crc_expected = M.crc_canfd([*stuffed, *sc], 17)
    assert parsed.crc_received == crc_expected
    # 동적 스터프를 뺀 비트 열로 계산하면 CRC 가 달라진다.
    unstuffed_crc = M.crc_canfd(header + M.bytes_to_bits(data) + sc, 17)
    assert unstuffed_crc != crc_expected


# ────────────────────────────── E. 시뮬레이션 ──────────────────────────────
def test_timeline_detects_all_faults_one_rep() -> None:
    for index, spec in enumerate(S.SCENARIOS):
        seed = M.seed_for(S.BASE_SEED, 9000 + index)
        res = S._run_timeline(seed, spec, fault_enabled=True)
        assert res["detected"] is True, spec.key
        assert res["violations"] > 0
        ctrl = S._run_timeline(seed, spec, fault_enabled=False)
        assert ctrl["violations"] == 0, spec.key
        assert res["frames"] == 120


def test_timeline_limit_is_undetected_and_normal_clean() -> None:
    seed = M.seed_for(S.BASE_SEED, 9100)
    lim = S._run_timeline(seed, LIMIT, fault_enabled=True)
    assert lim["detected"] is False and lim["violations"] == 0
    for branch, ids in S.NORMAL_BRANCHES.items():
        norm = S._run_timeline(seed, None, branch_ids=ids)
        assert norm["violations"] == 0, branch
        expected_map: dict[tuple[int, ...] | None, int] = {
            None: 120,
            (0x210, 0x221): 72,
            (0x232, 0x243): 48,
        }
        assert norm["frames"] == expected_map[ids]


def test_small_experiment_is_deterministic() -> None:
    first = S.run_experiment(trials=1, seed=S.BASE_SEED, normal_trials=1)
    second = S.run_experiment(trials=1, seed=S.BASE_SEED, normal_trials=1)
    assert json.dumps(first["scenarios"], sort_keys=True) == json.dumps(
        second["scenarios"], sort_keys=True
    )
    assert first["totals"]["fault_detected"] == 15
    assert first["totals"]["fault_attempts"] == 15
    assert first["totals"]["limit_detected"] == 0
    assert first["totals"]["normal_false_alarms"] == 0
    assert first["totals"]["control_violations"] == 0
    assert first["fixed_vectors"]["M243"]["duration_us"] == 211.0
    assert len(first["configs"]) == 4


def test_wilson_interval_known_values() -> None:
    assert M.wilson_interval_pct(0, 600) == (0.0, 0.6362)
    assert M.wilson_interval_pct(0, 200) == (0.0, 1.8845)
    assert M.wilson_interval_pct(0, 3200) == (0.0, 0.1199)
    assert M.wilson_interval_pct(3000, 3000) == (99.8721, 100.0)
    lo, hi = M.wilson_interval_pct(200, 200)
    assert lo == 98.1155 and hi == 100.0


# ────────────────────────────── F. 기록된 실행 ──────────────────────────────
def test_recorded_run_totals() -> None:
    run = _run_json()
    assert run["meta"]["seed"] == 20270102
    assert run["meta"]["trials"] == 200
    totals = run["totals"]
    assert totals["fault_detected"] == 3000 and totals["fault_attempts"] == 3000
    assert totals["limit_detected"] == 0
    assert totals["normal_false_alarms"] == 0
    assert totals["control_violations"] == 0
    assert totals["normal_frames"] == 48000
    assert set(run["scenarios"]) == {
        *SPECS, LIMIT.key
    }


def test_recorded_scenarios_expected_primaries() -> None:
    run = _run_json()
    for key, spec in SPECS.items():
        agg = run["scenarios"][key]
        assert agg["detected"] == 200
        assert agg["expected_primary"] == spec.expect_primary
        assert agg["primary_counts"].get(spec.expect_primary, 0) > 0
        assert agg["wilson_pct"] == [98.1155, 100.0]
        assert agg["max_tec"] <= 255
    limit = run["scenarios"][LIMIT.key]
    assert limit["violations"] == 0 and limit["wilson_pct"] == [0.0, 1.8845]


def test_recorded_gate_is_green() -> None:
    run = _run_json()
    result = G.evaluate(run)
    assert result["total"] == 493
    assert result["passed"] == 493 and result["green"] is True
    assert result["sections"]["scenarios"]["failed"] == 0


@pytest.mark.parametrize(
    "mutate",
    [
        "detected",
        "first_med",
        "reasons",
        "control",
        "vector",
        "normal",
        "total",
    ],
)
def test_recorded_gate_turns_red_on_tamper(mutate: str) -> None:
    run = copy.deepcopy(_run_json())
    if mutate == "detected":
        run["scenarios"]["crc17_corrupt"]["detected"] = 199
    elif mutate == "first_med":
        run["scenarios"]["brs_lost"]["first_ms"]["median"] += 5.0
    elif mutate == "reasons":
        run["scenarios"]["stuff_count_off"]["reason_counts"] = {
            "CRC_MISMATCH": 2200
        }
    elif mutate == "control":
        run["control"]["runs_with_violation"] = 1
    elif mutate == "vector":
        run["fixed_vectors"]["M243"]["crc_hex"] = "0x1ED110"
    elif mutate == "normal":
        run["normal"]["full_cycle"]["false_alarm_runs"] = 1
    elif mutate == "total":
        run["totals"]["fault_detected"] = 2999
    result = G.evaluate(run)
    assert result["green"] is False
    assert result["failed"] >= 1
