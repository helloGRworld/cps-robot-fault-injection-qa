"""차량 SW QA #23 — SecOC CMAC·신선도 값·키 수명·재전송 공격 단위 테스트.

모델(FV · 합성 키 파생 · HMAC 절단 MAC · 가상 수신기 결함 스위치 15종 ·
감독관), 시뮬레이션(15구간 150스텝 · 정상 3갈래 · 시나리오 14종 + 한계 1종 ·
대조), 게이트(1,846검사)를 확인한다.
"""

from __future__ import annotations

from typing import Any

import pytest

from experiments.vehicle_sw.secoc_cmac import gate_secoc23 as G
from experiments.vehicle_sw.secoc_cmac import secoc_model as MD
from experiments.vehicle_sw.secoc_cmac import secoc_sim as M
from experiments.vehicle_sw.secoc_cmac.secoc_model import (
    ANOMALY_LATCH_MS,
    AUTH_CAN_ID,
    BASE_SEED,
    DEFAULT_TRIALS,
    DOMAIN_AUTH,
    DOMAIN_FV_SYNC,
    DOMAIN_GENERIC,
    DOMAIN_ORDER,
    EMPTY_FAULTS,
    FAULT_DOMAINS,
    FAULT_SWITCHES,
    FRESHNESS_WINDOW,
    FV_SYNC_CAN_ID,
    KEY_EPOCHS,
    KEY_GRACE_MS,
    LIMITATION_KEY,
    MAC_BITS,
    MAC_LEN,
    MAX_BUILD_ATTEMPTS,
    RESYNC_WINDOW,
    SCENARIO_ORDER,
    STATUS_ACCEPTED,
    STATUS_BUILD_BUDGET_EXHAUSTED,
    STATUS_BUILT,
    STATUS_ORDER,
    STATUS_REJECT_FV_GAP,
    STATUS_REJECT_KEY_EXPIRED,
    STATUS_REJECT_KEY_UNKNOWN,
    STATUS_REJECT_LENGTH_MISMATCH,
    STATUS_REJECT_LOCKOUT,
    STATUS_REJECT_MAC_INVALID,
    STATUS_REJECT_REPLAY_DUPLICATE,
    STATUS_REJECT_REPLAY_OLD,
    STATUS_RESYNC_ACCEPTED,
    STATUS_RESYNC_REJECTED_KEY,
    STATUS_RESYNC_REJECTED_LENGTH,
    STATUS_RESYNC_REJECTED_MAC,
    STATUS_RESYNC_REJECTED_OUT_OF_WINDOW,
    STATUS_RESYNC_REJECTED_ROLLBACK,
    UNCLASSIFIED_REASON,
    VERIFY_FAIL_THRESHOLD,
    VERIFY_LOCKOUT_MS,
    AuthFrame,
    ControlMonitor,
    FreshnessValue,
    ReceiverState,
    SplitMix64,
    build_auth_frame,
    build_result,
    build_sync_frame,
    classify_mismatch,
    compute_mac,
    derive_epoch_key,
    mac_input,
    mac_input_without_fv,
    payload_for,
    seed_for,
    wilson_interval_pct,
)

TARGET_KEYS = [s.key for s in M.SCENARIOS if not s.limitation]
LIMITATION_KEYS = [s.key for s in M.SCENARIOS if s.limitation]
PAYLOAD_A = bytes(range(1, 9))
PAYLOAD_B = bytes(range(2, 10))
SCENARIOS_BY_KEY = M.SCENARIO_BY_KEY


# ── 헬퍼 ─────────────────────────────────────────────────────────────────────


def rx_with(faults: frozenset[str] = EMPTY_FAULTS) -> ReceiverState:
    rx = ReceiverState()
    rx.faults = faults
    return rx


def fv(msg: int, trip: int = 1, reset: int = 1) -> FreshnessValue:
    return FreshnessValue(trip, reset, msg)


def auth(
    msg: int,
    *,
    epoch: int = 0,
    trip: int = 1,
    reset: int = 1,
    payload: bytes = PAYLOAD_A,
) -> AuthFrame:
    return build_auth_frame(epoch, FreshnessValue(trip, reset, msg), payload)


def sync(proposed_msg: int, *, epoch: int = 0) -> Any:
    return build_sync_frame(epoch, fv(proposed_msg))


@pytest.fixture(scope="module")
def run() -> dict[str, Any]:
    return M.run_experiment()


@pytest.fixture(scope="module")
def checks(run: dict[str, Any]) -> list[dict[str, Any]]:
    return G.evaluate(run)


# ── 결정론 PRNG · Wilson ─────────────────────────────────────────────────────


def test_splitmix_deterministic() -> None:
    a = SplitMix64(12345)
    b = SplitMix64(12345)
    seq_a = [a.next_u64() for _ in range(5)]
    seq_b = [b.next_u64() for _ in range(5)]
    assert seq_a == seq_b
    assert len(set(seq_a)) == 5
    assert SplitMix64(1).next_u64() != SplitMix64(2).next_u64()


def test_splitmix_randrange_bounds() -> None:
    rng = SplitMix64(7)
    vals = [rng.randrange(10) for _ in range(50)]
    assert all(0 <= v < 10 for v in vals)
    vals2 = [rng.randrange(3, 7) for _ in range(50)]
    assert all(3 <= v < 7 for v in vals2)


def test_seed_for_deterministic_and_vectors() -> None:
    assert seed_for(BASE_SEED, 0) == seed_for(BASE_SEED, 0)
    assert seed_for(BASE_SEED, 0) != seed_for(BASE_SEED, 1)
    assert f"{seed_for(BASE_SEED, 0):016X}" == "7498159C96819B0C"
    assert f"{seed_for(BASE_SEED, 1):016X}" == "165499F289E56B77"


def test_payload_for_deterministic_and_distinct() -> None:
    p0 = payload_for(BASE_SEED, 0)
    assert len(p0) == 8
    assert p0 == payload_for(BASE_SEED, 0)
    assert p0 != payload_for(BASE_SEED, 1)
    assert payload_for(BASE_SEED, 2) != payload_for(BASE_SEED + 1, 2)


@pytest.mark.parametrize(
    ("successes", "total", "expected"),
    [
        (0, 600, (0.0, 0.6362)),
        (0, 200, (0.0, 1.8845)),
        (200, 200, (98.1155, 100.0)),
        (180, 200, (85.0594, 93.433)),
        (0, 3000, (0.0, 0.1279)),
        (2800, 2800, (99.863, 100.0)),
        (0, 0, (0.0, 100.0)),
    ],
)
def test_wilson_vectors(
    successes: int,
    total: int,
    expected: tuple[float, float],
) -> None:
    assert wilson_interval_pct(successes, total) == expected


# ── FV · 합성 키 · MAC ───────────────────────────────────────────────────────


def test_fv_pack_vector() -> None:
    sample = FreshnessValue(1, 2, 0x1234)
    assert sample.to_bytes().hex().upper() == "0001021234"
    assert len(sample.to_bytes()) == 5
    assert sample.to_hex() == "0001021234"


def test_fv_session_and_tuple() -> None:
    sample = FreshnessValue(7, 9, 0xABCD)
    assert sample.session() == (7, 9)
    assert sample.as_tuple() == (7, 9, 0xABCD)


def test_fv_masks_fields() -> None:
    sample = FreshnessValue(0x12345, 0x1AB, 0x1CDEF)
    assert sample.to_hex() == "2345ABCDEF"


def test_derive_epoch_key_vectors() -> None:
    assert len(derive_epoch_key(0)) == 32
    assert derive_epoch_key(0)[:8].hex().upper() == "0AA7276B74095D4A"
    assert derive_epoch_key(1)[:8].hex().upper() == "BB770F1D1072C1ED"
    assert derive_epoch_key(2)[:8].hex().upper() == "DD9085B344C95F50"
    assert derive_epoch_key(0) != derive_epoch_key(1)
    assert derive_epoch_key(1) != derive_epoch_key(2)


def test_synthetic_keyring_matches_derivation() -> None:
    for epoch in KEY_EPOCHS:
        assert MD.SYNTHETIC_KEYRING[epoch] == derive_epoch_key(epoch)


def test_mac_input_domain_separation() -> None:
    sample = fv(1)
    a = mac_input(DOMAIN_AUTH, AUTH_CAN_ID, 0, sample, PAYLOAD_A)
    b = mac_input(DOMAIN_GENERIC, AUTH_CAN_ID, 0, sample, PAYLOAD_A)
    c = mac_input(
        DOMAIN_FV_SYNC, FV_SYNC_CAN_ID, 0, sample, MD.SYNC_PAYLOAD
    )
    assert a != b
    assert a != c
    assert a == mac_input(
        DOMAIN_AUTH, AUTH_CAN_ID, 0, sample, PAYLOAD_A
    )


def test_mac_input_changes_with_fv_payload_epoch_can_id() -> None:
    base = mac_input(DOMAIN_AUTH, AUTH_CAN_ID, 0, fv(1), PAYLOAD_A)
    assert base != mac_input(
        DOMAIN_AUTH, AUTH_CAN_ID, 0, fv(2), PAYLOAD_A
    )
    assert base != mac_input(
        DOMAIN_AUTH, AUTH_CAN_ID, 0, fv(1), PAYLOAD_B
    )
    assert base != mac_input(
        DOMAIN_AUTH, AUTH_CAN_ID, 1, fv(1), PAYLOAD_A
    )
    assert base != mac_input(
        DOMAIN_AUTH, 0x181, 0, fv(1), PAYLOAD_A
    )


def test_mac_input_without_fv_differs() -> None:
    with_fv = mac_input(DOMAIN_AUTH, AUTH_CAN_ID, 0, fv(1), PAYLOAD_A)
    without = mac_input_without_fv(
        DOMAIN_AUTH, AUTH_CAN_ID, 0, PAYLOAD_A
    )
    assert with_fv != without
    assert len(with_fv) - len(without) == 5


def test_compute_mac_length_and_vectors() -> None:
    key = derive_epoch_key(0)
    mac = compute_mac(key, DOMAIN_AUTH, AUTH_CAN_ID, 0, fv(1), PAYLOAD_A)
    assert len(mac) == MAC_LEN == 3
    assert MAC_BITS == 24
    assert mac.hex().upper() == "A6E650"
    assert mac == compute_mac(
        key, DOMAIN_AUTH, AUTH_CAN_ID, 0, fv(1), PAYLOAD_A
    )


def test_compute_mac_domain_and_epoch_differences() -> None:
    key = derive_epoch_key(0)
    a = compute_mac(key, DOMAIN_AUTH, AUTH_CAN_ID, 0, fv(1), PAYLOAD_A)
    b = compute_mac(key, DOMAIN_GENERIC, AUTH_CAN_ID, 0, fv(1), PAYLOAD_A)
    c = compute_mac(
        derive_epoch_key(1),
        DOMAIN_AUTH,
        AUTH_CAN_ID,
        1,
        fv(1),
        PAYLOAD_A,
    )
    assert a != b
    assert a != c


def test_auth_mac_and_without_fv_helpers() -> None:
    frame = auth(1)
    assert frame.mac == MD.auth_mac(0, fv(1), PAYLOAD_A)
    assert frame.mac == build_auth_frame(0, fv(1), PAYLOAD_A).mac
    no_fv = MD.auth_mac_without_fv(0, PAYLOAD_A)
    assert no_fv == MD.compute_mac_without_fv(
        derive_epoch_key(0), DOMAIN_AUTH, AUTH_CAN_ID, 0, PAYLOAD_A
    )
    assert no_fv != frame.mac


def test_sync_mac_sample_and_domain() -> None:
    sample = build_sync_frame(0, fv(5))
    assert sample.mac.hex().upper() == "F83D6C"
    assert sample.mac == MD.sync_mac(0, fv(5))
    assert sample.mac != MD.auth_mac(0, fv(5), MD.SYNC_PAYLOAD)


@pytest.mark.parametrize(
    ("forced", "ignore", "expected"),
    [
        (0, False, (STATUS_BUILT, 1)),
        (3, False, (STATUS_BUILT, 4)),
        (4, False, (STATUS_BUILD_BUDGET_EXHAUSTED, 4)),
        (4, True, (STATUS_BUILT, 5)),
        (10, True, (STATUS_BUILT, 11)),
    ],
)
def test_build_result_cases(
    forced: int,
    ignore: bool,
    expected: tuple[str, int],
) -> None:
    assert build_result(forced, ignore_budget=ignore) == expected


# ── 수신기 기본 신선도 · 재전송 · 동기화 ─────────────────────────────────────


def test_receiver_initial_state() -> None:
    rx = ReceiverState()
    assert rx.active_epoch == 0
    assert rx.grace_epoch is None
    assert rx.grace_until_ms == 0
    assert (rx.last_trip, rx.last_reset, rx.last_msg) == (0, 0, 0)
    assert rx.lockout_until_ms == 0
    assert rx.verify_fail_count == 0
    assert rx.view() == (0, None, 0, 0, 0, 0, 0)


def test_first_frame_accept_and_duplicate_reject() -> None:
    rx = rx_with()
    assert rx.verify(auth(1), 0) == STATUS_ACCEPTED
    assert rx.verify(auth(1), 80) == STATUS_REJECT_REPLAY_DUPLICATE
    assert rx.view()[3:] == (1, 1, 1, 0)


def test_next_frame_accept_and_older_reject() -> None:
    rx = rx_with()
    assert rx.verify(auth(1), 0) == STATUS_ACCEPTED
    assert rx.verify(auth(2), 80) == STATUS_ACCEPTED
    assert rx.verify(auth(1), 160) == STATUS_REJECT_REPLAY_OLD
    assert rx.last_msg == 2


def test_freshness_gap_reject_and_window_edge_accept() -> None:
    rx = rx_with()
    assert rx.verify(auth(1), 0) == STATUS_ACCEPTED
    assert rx.verify(auth(6), 80) == STATUS_REJECT_FV_GAP
    assert rx.last_msg == 1
    assert rx.verify(auth(5), 160) == STATUS_ACCEPTED
    assert rx.last_msg == 5


def test_new_session_accept_and_bounds() -> None:
    rx = rx_with()
    assert rx.verify(auth(1, reset=1), 0) == STATUS_ACCEPTED
    assert rx.verify(auth(5, reset=2), 80) == STATUS_REJECT_FV_GAP
    assert rx.verify(auth(1, reset=2), 160) == STATUS_ACCEPTED
    assert rx.last_reset == 2
    assert rx.last_msg == 1


def test_old_session_rejected() -> None:
    rx = rx_with()
    assert rx.verify(auth(2, reset=2), 0) == STATUS_ACCEPTED
    assert rx.verify(auth(3, reset=1), 80) == STATUS_REJECT_REPLAY_OLD


def test_success_resets_fail_count() -> None:
    rx = rx_with()
    bad = AuthFrame(AUTH_CAN_ID, 0, fv(1), PAYLOAD_A, b"\x00\x00\x00")
    assert rx.verify(bad, 0) == STATUS_REJECT_MAC_INVALID
    assert rx.verify_fail_count == 1
    assert rx.verify(auth(1), 80) == STATUS_ACCEPTED
    assert rx.verify_fail_count == 0


def test_resync_accept_delta_12_and_update() -> None:
    rx = rx_with()
    assert rx.verify(auth(1), 0) == STATUS_ACCEPTED
    assert rx.verify_sync(sync(13), 80) == STATUS_RESYNC_ACCEPTED
    assert rx.last_msg == 13
    assert rx.verify(auth(14), 160) == STATUS_ACCEPTED


def test_resync_reject_delta_13() -> None:
    rx = rx_with()
    assert rx.verify(auth(1), 0) == STATUS_ACCEPTED
    assert rx.verify_sync(sync(14), 80) == (
        STATUS_RESYNC_REJECTED_OUT_OF_WINDOW
    )
    assert rx.last_msg == 1


def test_resync_reject_rollback() -> None:
    rx = rx_with()
    assert rx.verify(auth(4), 0) == STATUS_ACCEPTED
    assert rx.verify_sync(sync(3), 80) == (
        STATUS_RESYNC_REJECTED_ROLLBACK
    )
    assert rx.verify_sync(sync(4), 160) == (
        STATUS_RESYNC_REJECTED_ROLLBACK
    )
    assert rx.last_msg == 4


def test_resync_bad_mac_and_length_and_key() -> None:
    rx = rx_with()
    assert rx.verify(auth(1), 0) == STATUS_ACCEPTED
    good = sync(3)
    forged = MD.SyncFrame(
        good.epoch, good.proposed, bytes([good.mac[0] ^ 0x80]) + good.mac[1:]
    )
    assert rx.verify_sync(forged, 80) == STATUS_RESYNC_REJECTED_MAC
    short = MD.SyncFrame(good.epoch, good.proposed, good.mac[:2])
    assert rx.verify_sync(short, 160) == STATUS_RESYNC_REJECTED_LENGTH
    unknown = MD.SyncFrame(9, fv(3), bytes(MAC_LEN))
    assert rx.verify_sync(unknown, 240) == STATUS_RESYNC_REJECTED_KEY


def test_resync_new_session_accepts_msg_1_to_12() -> None:
    rx = rx_with()
    assert rx.verify(auth(1), 0) == STATUS_ACCEPTED
    proposed = FreshnessValue(1, 2, RESYNC_WINDOW)
    frame = build_sync_frame(0, proposed)
    assert rx.verify_sync(frame, 80) == STATUS_RESYNC_ACCEPTED
    assert (rx.last_reset, rx.last_msg) == (2, RESYNC_WINDOW)


def test_resync_new_session_rejects_msg_13() -> None:
    rx = rx_with()
    assert rx.verify(auth(1), 0) == STATUS_ACCEPTED
    frame = build_sync_frame(0, FreshnessValue(1, 2, 13))
    assert rx.verify_sync(frame, 80) == (
        STATUS_RESYNC_REJECTED_OUT_OF_WINDOW
    )


# ── MAC · 길이 · 인증 잠금 결함 ──────────────────────────────────────────────


def test_bad_mac_rejected() -> None:
    rx = rx_with()
    frame = auth(1)
    bad = AuthFrame(
        frame.can_id,
        frame.epoch,
        frame.fv,
        frame.payload,
        bytes([frame.mac[0] ^ 0x80]) + frame.mac[1:],
    )
    assert rx.verify(bad, 0) == STATUS_REJECT_MAC_INVALID
    assert rx.verify_fail_count == 1


def test_short_mac_rejected() -> None:
    rx = rx_with()
    frame = auth(1)
    short = AuthFrame(
        frame.can_id, frame.epoch, frame.fv, frame.payload, frame.mac[:2]
    )
    assert rx.verify(short, 0) == STATUS_REJECT_LENGTH_MISMATCH
    assert rx.verify_fail_count == 0


def test_verify_fail_threshold_lockout_and_expiry() -> None:
    rx = rx_with()
    for idx in range(VERIFY_FAIL_THRESHOLD):
        frame = auth(idx + 1)
        bad = AuthFrame(
            frame.can_id,
            frame.epoch,
            frame.fv,
            frame.payload,
            bytes([frame.mac[0] ^ 0x80]) + frame.mac[1:],
        )
        assert rx.verify(bad, idx * 80) == STATUS_REJECT_MAC_INVALID
    assert rx.lockout_until_ms == 160 + VERIFY_LOCKOUT_MS == 640
    assert rx.verify(auth(4), 240) == STATUS_REJECT_LOCKOUT
    assert rx.verify(auth(4), 640) == STATUS_ACCEPTED
    assert rx.lockout_until_ms == 0


def test_tampered_payload_fault_accepts() -> None:
    rx = rx_with(frozenset({"tampered_payload_accepted"}))
    frame = auth(1)
    tampered = AuthFrame(
        frame.can_id,
        frame.epoch,
        frame.fv,
        bytes([frame.payload[0] ^ 0x01]) + frame.payload[1:],
        frame.mac,
    )
    assert rx.verify(tampered, 0) == STATUS_ACCEPTED
    normal = rx_with()
    assert normal.verify(tampered, 0) == STATUS_REJECT_MAC_INVALID


def test_mac_prefix_fault_accepts_prefix_only() -> None:
    frame = auth(1)
    forged = AuthFrame(
        frame.can_id,
        frame.epoch,
        frame.fv,
        frame.payload,
        frame.mac[:1] + bytes(MAC_LEN - 1),
    )
    assert rx_with().verify(forged, 0) == STATUS_REJECT_MAC_INVALID
    rx = rx_with(frozenset({"mac_prefix_only_compare"}))
    assert rx.verify(forged, 0) == STATUS_ACCEPTED


def test_mac_length_fault_accepts_short_mac() -> None:
    frame = auth(1)
    short = AuthFrame(
        frame.can_id, frame.epoch, frame.fv, frame.payload, frame.mac[:2]
    )
    assert rx_with().verify(short, 0) == STATUS_REJECT_LENGTH_MISMATCH
    rx = rx_with(frozenset({"mac_length_mismatch_accepted"}))
    assert rx.verify(short, 0) == STATUS_ACCEPTED


def test_mac_excludes_freshness_fault_accepts_unbound_mac() -> None:
    fv1 = fv(1)
    mac = MD.auth_mac_without_fv(0, PAYLOAD_A)
    frame = AuthFrame(AUTH_CAN_ID, 0, fv1, PAYLOAD_A, mac)
    assert rx_with().verify(frame, 0) == STATUS_REJECT_MAC_INVALID
    rx = rx_with(frozenset({"mac_excludes_freshness"}))
    assert rx.verify(frame, 0) == STATUS_ACCEPTED


def test_domain_separation_omitted_accepts_generic_domain() -> None:
    mac = MD.auth_mac(0, fv(1), PAYLOAD_A, domain=DOMAIN_GENERIC)
    frame = AuthFrame(AUTH_CAN_ID, 0, fv(1), PAYLOAD_A, mac)
    assert rx_with().verify(frame, 0) == STATUS_REJECT_MAC_INVALID
    rx = rx_with(frozenset({"domain_separation_omitted"}))
    assert rx.verify(frame, 0) == STATUS_ACCEPTED


def test_verify_fail_threshold_fault_ignores_lockout() -> None:
    rx = rx_with(frozenset({"verify_fail_threshold_ignored"}))
    for idx in range(VERIFY_FAIL_THRESHOLD):
        frame = auth(idx + 1)
        bad = AuthFrame(
            frame.can_id,
            frame.epoch,
            frame.fv,
            frame.payload,
            bytes([frame.mac[0] ^ 0x80]) + frame.mac[1:],
        )
        assert rx.verify(bad, idx * 80) == STATUS_REJECT_MAC_INVALID
    assert rx.lockout_until_ms == 0
    assert rx.verify_fail_count == 0
    assert rx.verify(auth(4), 240) == STATUS_ACCEPTED


# ── 키 회전 · 만료 · 롤백 ────────────────────────────────────────────────────


def test_rotate_sets_grace_window() -> None:
    rx = rx_with()
    assert rx.rotate(1, 4000) is True
    assert rx.active_epoch == 1
    assert rx.grace_epoch == 0
    assert rx.grace_until_ms == 4000 + KEY_GRACE_MS == 4400


def test_grace_epoch_accept_then_expired_reject() -> None:
    rx = rx_with()
    rx.rotate(1, 4000)
    assert rx.verify(auth(1, epoch=0), 4080) == STATUS_ACCEPTED
    assert rx.verify(auth(2, epoch=0), 4400) == STATUS_REJECT_KEY_EXPIRED
    assert rx.verify(auth(2, epoch=1), 4400) == STATUS_ACCEPTED


def test_unknown_epoch_rejected() -> None:
    rx = rx_with()
    frame = AuthFrame(AUTH_CAN_ID, 9, fv(1), PAYLOAD_A, bytes(MAC_LEN))
    assert rx.verify(frame, 0) == STATUS_REJECT_KEY_UNKNOWN


def test_key_expired_fault_accepts_old_epoch() -> None:
    rx = rx_with(frozenset({"key_expired_frame_accepted"}))
    rx.rotate(1, 4000)
    assert rx.verify(auth(1, epoch=0), 4080) == STATUS_ACCEPTED
    assert rx.verify(auth(2, epoch=0), 4400) == STATUS_ACCEPTED
    assert rx.last_msg == 2


def test_key_rotation_not_applied_fault() -> None:
    rx = rx_with(frozenset({"key_rotation_not_applied"}))
    assert rx.rotate(2, 4800) is False
    assert rx.active_epoch == 0
    assert rx.grace_epoch is None


def test_key_epoch_rollback_fault_accepts_retired_epoch() -> None:
    rx = rx_with(frozenset({"key_epoch_rollback_accepted"}))
    rx.rotate(1, 4000)
    rx.rotate(2, 4800)
    assert rx.verify(auth(1, epoch=1), 5600) == STATUS_ACCEPTED
    normal = rx_with()
    normal.rotate(1, 4000)
    normal.rotate(2, 4800)
    assert normal.verify(auth(1, epoch=1), 5600) == (
        STATUS_REJECT_KEY_EXPIRED
    )


def test_key_rotation_sequence_active_epoch() -> None:
    rx = rx_with()
    rx.rotate(1, 4000)
    rx.rotate(2, 4800)
    assert rx.active_epoch == 2
    assert rx.grace_epoch == 1
    assert rx.grace_until_ms == 5200
    assert rx.verify(auth(1, epoch=2), 5600) == STATUS_ACCEPTED


# ── 재전송 · 역순 · 동기화 결함 ──────────────────────────────────────────────


def test_replay_old_fault_accepts_duplicate_and_old() -> None:
    rx = rx_with(frozenset({"replay_old_frame_accepted"}))
    assert rx.verify(auth(1), 0) == STATUS_ACCEPTED
    assert rx.verify(auth(2), 80) == STATUS_ACCEPTED
    assert rx.verify(auth(1), 160) == STATUS_ACCEPTED
    assert rx.last_msg == 1


def test_out_of_order_fault_accepts_lower_within_window() -> None:
    rx = rx_with(frozenset({"out_of_order_lower_counter_accepted"}))
    assert rx.verify(auth(2), 0) == STATUS_ACCEPTED
    assert rx.verify(auth(1), 80) == STATUS_ACCEPTED
    assert rx.last_msg == 1


def test_out_of_order_fault_still_rejects_far_lower() -> None:
    rx = rx_with(frozenset({"out_of_order_lower_counter_accepted"}))
    assert rx.verify(auth(4), 0) == STATUS_ACCEPTED
    assert rx.verify(auth(5), 80) == STATUS_ACCEPTED
    assert rx.verify(auth(6), 160) == STATUS_ACCEPTED
    assert rx.verify(auth(1), 240) == STATUS_REJECT_REPLAY_OLD


def test_resync_beyond_window_fault_accepts_delta_13() -> None:
    rx = rx_with(frozenset({"resync_beyond_window_accepted"}))
    assert rx.verify(auth(1), 0) == STATUS_ACCEPTED
    assert rx.verify_sync(sync(14), 80) == STATUS_RESYNC_ACCEPTED
    assert rx.last_msg == 14


def test_resync_rollback_fault_accepts_backward() -> None:
    rx = rx_with(frozenset({"resync_rolls_counter_backward"}))
    assert rx.verify(auth(4), 0) == STATUS_ACCEPTED
    assert rx.verify_sync(sync(3), 80) == STATUS_RESYNC_ACCEPTED
    assert rx.last_msg == 3


# ── 상태 복사 · 복구 · 감독관 ────────────────────────────────────────────────


def test_copy_from_and_hard_reset_and_reload() -> None:
    ref = rx_with()
    ref.rotate(1, 4000)
    assert ref.verify(auth(1), 4080) == STATUS_ACCEPTED
    flt = rx_with()
    flt.copy_from(ref)
    assert flt.view() == ref.view()
    flt.hard_reset_session(1, 5)
    assert (flt.last_reset, flt.last_msg) == (5, 0)
    assert flt.verify_fail_count == 0
    assert flt.lockout_until_ms == 0
    flt.reload_keys(ref)
    assert flt.view() == ref.view()


def test_state_key_is_repr_of_view() -> None:
    rx = rx_with()
    assert rx.state_key() == repr(rx.view())
    before = rx.state_key()
    assert rx.verify(auth(1), 0) == STATUS_ACCEPTED
    assert rx.state_key() != before


def test_classify_mismatch_cases() -> None:
    for key in TARGET_KEYS:
        assert classify_mismatch(key, "A", "B") == key
    assert classify_mismatch(LIMITATION_KEY, "A", "A") == LIMITATION_KEY
    assert classify_mismatch("normal", "A", "B") == UNCLASSIFIED_REASON
    assert classify_mismatch("normal", "A", "A") == UNCLASSIFIED_REASON


def test_monitor_no_mismatch_no_flags() -> None:
    mon = ControlMonitor()
    view = (0, None, 0, 0, 0, 0, 0)
    assert (
        mon.checkpoint(
            0,
            "normal",
            ref_view=view,
            flt_view=view,
            ref_resp="IDLE",
            flt_resp="IDLE",
            converged=True,
        )
        == []
    )
    assert mon.checkpoints == 1
    assert mon.fault_log == []
    assert mon.active_domains() == ()


def test_monitor_latches_and_clears() -> None:
    mon = ControlMonitor()
    before = (0, None, 0, 0, 0, 0, 0)
    after = (0, None, 0, 1, 1, 1, 0)
    key = TARGET_KEYS[0]
    assert mon.checkpoint(
        100,
        key,
        ref_view=before,
        flt_view=after,
        ref_resp=STATUS_REJECT_REPLAY_DUPLICATE,
        flt_resp=STATUS_ACCEPTED,
        converged=False,
    ) == [key]
    assert mon.checkpoint(
        180,
        key,
        ref_view=before,
        flt_view=after,
        ref_resp=STATUS_REJECT_REPLAY_DUPLICATE,
        flt_resp=STATUS_ACCEPTED,
        converged=False,
    ) == [key]
    assert mon.fault_counts[key] == 2
    assert mon.fault_times[key] == 100
    assert mon.latched == {key: 180}
    assert mon.active_domains() == (FAULT_DOMAINS[key],)
    assert mon.checkpoint(
        260,
        "normal",
        ref_view=before,
        flt_view=before,
        ref_resp="IDLE",
        flt_resp="IDLE",
        converged=True,
    ) == []
    assert mon.latched == {}
    assert mon.latched_cleared_t == 260
    assert mon.active_reason is None


def test_monitor_response_only_mismatch() -> None:
    mon = ControlMonitor()
    view = (0, None, 0, 0, 0, 0, 0)
    key = "build_attempt_budget_ignored"
    assert mon.checkpoint(
        0,
        key,
        ref_view=view,
        flt_view=view,
        ref_resp=STATUS_BUILD_BUDGET_EXHAUSTED,
        flt_resp=STATUS_BUILT,
        converged=True,
    ) == [key]
    assert mon.active_domains() == ("CONFIG",)


def test_monitor_unclassified_reason() -> None:
    mon = ControlMonitor()
    a = (0, None, 0, 0, 0, 0, 0)
    b = (0, None, 0, 1, 1, 1, 0)
    assert mon.checkpoint(
        0,
        "normal",
        ref_view=a,
        flt_view=b,
        ref_resp="X",
        flt_resp="Y",
        converged=False,
    ) == [UNCLASSIFIED_REASON]


def test_anomaly_latch_constant() -> None:
    assert ANOMALY_LATCH_MS == 300


# ── 스케줄 · 시나리오 정의 ───────────────────────────────────────────────────


def test_schedule_shape() -> None:
    sched = M.build_schedule()
    assert len(sched.steps) == 150
    assert sched.end_ms == 12000
    assert sched.phase_order == M.ALL_PHASES
    assert len(sched.phase_order) == 15
    assert sched.steps[0].t_ms == 0
    assert sched.steps[-1].t_ms == 11920
    assert all(
        sched.steps[i].t_ms == i * 80 for i in range(len(sched.steps))
    )
    counts = {}
    for step in sched.steps:
        counts[step.phase] = counts.get(step.phase, 0) + 1
    assert all(v == 10 for v in counts.values())
    assert len(counts) == 15


def test_schedule_action_counts() -> None:
    codes = [s.action.code for s in M._BASE_SCHEDULE.steps]
    assert codes.count("V_FRESH") == 109
    assert codes.count("V_FRESH_EPOCH") == 4
    assert codes.count("RESET_SESSION") == 13
    assert codes.count("ROTATE") == 2
    assert codes.count("RESYNC_TX") == 3
    assert codes.count("FORCED_BUILD") == 2
    assert codes.count("DROP_FRAMES") == 2


def test_scenario_specs_shape() -> None:
    assert len(M.SCENARIOS) == 15
    assert len(TARGET_KEYS) == 14
    assert LIMITATION_KEYS == [LIMITATION_KEY]
    assert [s.key for s in M.SCENARIOS] == list(SCENARIO_ORDER)
    assert len(set(SCENARIO_ORDER)) == 15
    assert set(FAULT_SWITCHES) == set(SCENARIO_ORDER)
    assert set(FAULT_DOMAINS.values()) == set(DOMAIN_ORDER)
    assert all(s.switch == s.key for s in M.SCENARIOS)


def test_scenario_windows_in_range_and_cover_target_steps() -> None:
    step_times = {s.t_ms for s in M._BASE_SCHEDULE.steps}
    for spec in M.SCENARIOS:
        assert 0 <= spec.fault_start_ms < spec.fault_end_ms <= 12000
        assert spec.fault_start_ms in step_times
        if not spec.limitation:
            assert spec.fault_end_ms > spec.fault_start_ms


def test_scenario_domains_distribution() -> None:
    counts = {d: 0 for d in DOMAIN_ORDER}
    for key in TARGET_KEYS:
        counts[FAULT_DOMAINS[key]] += 1
    assert counts == {
        "FV": 1,
        "MAC": 2,
        "KEY": 3,
        "REPLAY": 2,
        "RESYNC": 2,
        "AUTH": 2,
        "LENGTH": 1,
        "CONFIG": 1,
    }


def test_normal_phases_contract() -> None:
    assert len(M.NORMAL_FAMILIES) == 3
    assert M.NORMAL_PHASES["normal_full_flow"] == M.ALL_PHASES
    assert len(M.NORMAL_PHASES["normal_freshness_replay"]) == 5
    assert len(M.NORMAL_PHASES["normal_key_auth_lifecycle"]) == 10
    all_phase_set = set(M.ALL_PHASES)
    for phases in M.NORMAL_PHASES.values():
        assert set(phases) <= all_phase_set


# ── 실행 결과: 정상 3갈래 ────────────────────────────────────────────────────


def test_run_metadata(run: dict[str, Any]) -> None:
    assert run["schema_version"] == 1
    assert run["base_seed"] == BASE_SEED == 20261246
    assert run["experiment"] == "vehicle_sw/secoc_cmac"
    assert run["title"] == MD.TITLE
    assert run["scenario_order"] == list(SCENARIO_ORDER)
    assert len(run["scenario_order"]) == 15
    assert run["runtime_sec"] >= 0


def test_thresholds_shape(run: dict[str, Any]) -> None:
    th = run["thresholds"]
    assert th["trials_per_scenario"] == DEFAULT_TRIALS == 200
    assert th["normal_trials_per_family"] == 200
    assert th["mac_bits"] == 24
    assert th["freshness_window"] == FRESHNESS_WINDOW == 4
    assert th["resync_window"] == RESYNC_WINDOW == 12
    assert th["verify_fail_threshold"] == VERIFY_FAIL_THRESHOLD == 3
    assert th["verify_lockout_ms"] == VERIFY_LOCKOUT_MS == 480
    assert th["max_build_attempts"] == MAX_BUILD_ATTEMPTS == 4
    assert th["key_grace_ms"] == KEY_GRACE_MS == 400
    assert th["anomaly_latch_ms"] == ANOMALY_LATCH_MS == 300
    assert th["schedule_end_ms"] == 12000
    assert th["schedule_steps"] == 150
    assert th["schedule_phases"] == 15
    assert th["expected_scenarios"] == 14
    assert th["limitation_scenarios"] == 1
    assert th["scenario_count"] == 15
    assert th["probe_vector_count"] == 27


def test_normal_totals(run: dict[str, Any]) -> None:
    n = run["normal"]
    assert n["trials_per_family"] == 200
    assert n["trials"] == 600
    assert n["false_alarms"] == 0
    assert n["false_positive_rate_pct"] == 0.0
    assert n["wilson95_upper_pct"] == 0.6362
    assert n["verify_requests_total"] == 50800
    assert n["resync_requests_total"] == 1200
    assert n["build_requests_total"] == 800
    assert n["verify_accepted_total"] == 43600
    assert n["verify_rejected_total"] == 7200
    assert n["resync_accepted_total"] == 400
    assert n["resync_rejected_total"] == 800
    assert n["rotations_total"] == 800
    assert n["resets_total"] == 5200
    assert n["dropped_frames_total"] == 8000
    assert n["build_attempts_ref_total"] == 3200
    assert n["build_attempts_flt_total"] == 3200
    assert n["build_exhausted_ref_total"] == 400
    assert n["build_exhausted_flt_total"] == 400
    assert n["checkpoints_total"] == 60000
    assert n["event_count_total"] == 0


def test_normal_histograms(run: dict[str, Any]) -> None:
    n = run["normal"]
    assert n["verify_hist_total"] == {
        "ACCEPTED": 43600,
        "REJECT_FV_GAP": 400,
        "REJECT_KEY_EXPIRED": 800,
        "REJECT_LENGTH_MISMATCH": 400,
        "REJECT_LOCKOUT": 400,
        "REJECT_MAC_INVALID": 2800,
        "REJECT_REPLAY_DUPLICATE": 1200,
        "REJECT_REPLAY_OLD": 1200,
    }
    assert n["resync_hist_total"] == {
        "RESYNC_ACCEPTED": 400,
        "RESYNC_REJECTED_OUT_OF_WINDOW": 400,
        "RESYNC_REJECTED_ROLLBACK": 400,
    }
    assert n["build_hist_total"] == {
        "BUILD_BUDGET_EXHAUSTED": 400,
        "BUILT": 400,
    }


@pytest.mark.parametrize(
    ("family", "verify", "resync", "build", "accept", "resets", "checks"),
    [
        ("normal_full_flow", 25400, 600, 400, 21800, 2600, 30000),
        ("normal_freshness_replay", 8200, 600, 0, 6800, 800, 10000),
        ("normal_key_auth_lifecycle", 17200, 0, 400, 15000, 1800, 20000),
    ],
)
def test_normal_family_totals(
    run: dict[str, Any],
    family: str,
    verify: int,
    resync: int,
    build: int,
    accept: int,
    resets: int,
    checks: int,
) -> None:
    fam = run["normal"]["families"][family]
    assert fam["trials"] == 200
    assert fam["false_alarms"] == 0
    assert fam["verify_requests_total"] == verify
    assert fam["resync_requests_total"] == resync
    assert fam["build_requests_total"] == build
    assert fam["verify_accepted_total"] == accept
    assert fam["resets_total"] == resets
    assert fam["checkpoints_total"] == checks
    assert fam["event_count_total"] == 0


def test_normal_family_phase_lists(run: dict[str, Any]) -> None:
    for family in M.NORMAL_FAMILIES:
        fam = run["normal"]["families"][family]
        assert fam["phases"] == list(M.NORMAL_PHASES[family])
        assert fam["label"] == M.NORMAL_FAMILY_LABELS[family]
        per = fam["verify_requests_per_trial"]
        assert per["min"] == per["median"] == per["max"]


# ── 실행 결과: 시나리오 · 한계 · 대조 ────────────────────────────────────────


def test_totals_scenario(run: dict[str, Any]) -> None:
    t = run["totals"]
    assert t["target_scenarios"] == 14
    assert t["limitation_scenarios"] == 1
    assert t["target_trials"] == 2800
    assert t["detected"] == 2800
    assert t["detection_rate_pct"] == 100.0
    assert t["wilson95_lower_pct"] == 99.863
    assert t["wilson95_upper_pct"] == 100.0
    assert t["isolated"] == 3000
    assert t["recovered"] == 3000
    assert t["limitation_trials"] == 200
    assert t["limitation_detected"] == 0
    assert t["limitation_wilson95_upper_pct"] == 1.8845
    assert t["control_trials"] == 3000
    assert t["control_false_alarms"] == 0
    assert t["control_wilson95_upper_pct"] == 0.1279
    assert t["normal_trials"] == 600
    assert t["normal_false_alarms"] == 0
    assert t["normal_wilson95_upper_pct"] == 0.6362


def test_totals_activity(run: dict[str, Any]) -> None:
    t = run["totals"]
    assert t["exchanges"] == 381000
    assert t["verify_requests"] == 381000
    assert t["resync_requests"] == 9000
    assert t["build_requests"] == 6000
    assert t["verify_accepted"] == 327000
    assert t["verify_rejected"] == 54000
    assert t["resync_accepted"] == 3000
    assert t["resync_rejected"] == 6000
    assert t["fault_events"] == 3000
    assert t["build_attempts_ref"] == 24000
    assert t["build_attempts_flt"] == 24200
    assert t["build_exhausted_ref"] == 3000
    assert t["build_exhausted_flt"] == 2800
    assert t["leak_copies_flt"] == 15200
    assert t["rotations"] == 6000
    assert t["resets"] == 39000
    assert t["dropped_frames"] == 60000


FIRST_DETECTIONS = {
    "replay_old_frame_accepted": 960,
    "out_of_order_lower_counter_accepted": 1840,
    "resync_beyond_window_accepted": 2800,
    "resync_rolls_counter_backward": 3360,
    "key_expired_frame_accepted": 4400,
    "key_rotation_not_applied": 4800,
    "key_epoch_rollback_accepted": 5600,
    "mac_excludes_freshness": 6480,
    "tampered_payload_accepted": 7280,
    "mac_prefix_only_compare": 8080,
    "mac_length_mismatch_accepted": 8880,
    "verify_fail_threshold_ignored": 9760,
    "build_attempt_budget_ignored": 10400,
    "domain_separation_omitted": 11280,
    LIMITATION_KEY: None,
}

RECOVERY_MEDIANS = {
    "replay_old_frame_accepted": 1260,
    "out_of_order_lower_counter_accepted": 2140,
    "resync_beyond_window_accepted": 3100,
    "resync_rolls_counter_backward": 3660,
    "key_expired_frame_accepted": 4700,
    "key_rotation_not_applied": 5100,
    "key_epoch_rollback_accepted": 5900,
    "mac_excludes_freshness": 6780,
    "tampered_payload_accepted": 7580,
    "mac_prefix_only_compare": 8380,
    "mac_length_mismatch_accepted": 9180,
    "verify_fail_threshold_ignored": 10140,
    "build_attempt_budget_ignored": 10700,
    "domain_separation_omitted": 11580,
    LIMITATION_KEY: None,
}


@pytest.mark.parametrize("key", SCENARIO_ORDER)
def test_scenario_detection_expected(
    run: dict[str, Any], key: str
) -> None:
    s = run["scenarios"][key]
    spec = SCENARIOS_BY_KEY[key]
    if spec.limitation:
        assert s["detected"] == 0
        assert s["expected_reasons"] == []
        assert s["expected_domains"] == []
    else:
        assert s["detected"] == 200
        assert s["trials"] == 200
        assert s["expected_reasons"] == [key]
        assert s["expected_domains"] == [spec.domain]
    assert s["isolated"] == 200
    assert s["recovered"] == 200
    assert s["extra_reasons"] == []
    assert s["control_trials"] == 200
    assert s["control_false_alarms"] == 0
    assert s["out_of_window_false_alarm_trials"] == 0
    assert s["state_converged_end"] is True
    assert len(s["state_digest_end"]) == 16


@pytest.mark.parametrize("key", SCENARIO_ORDER)
def test_scenario_first_detection_expected(
    run: dict[str, Any], key: str
) -> None:
    s = run["scenarios"][key]
    assert s["first_detection_time_ms"] == FIRST_DETECTIONS[key]
    if FIRST_DETECTIONS[key] is None:
        assert s["detection_latency_ms"] is None
        assert s["event_count_total"] == 0
    else:
        spec = SCENARIOS_BY_KEY[key]
        assert s["detection_latency_ms"] == (
            FIRST_DETECTIONS[key] - spec.fault_start_ms
        )
        assert s["event_count_total"] > 0


@pytest.mark.parametrize("key", SCENARIO_ORDER)
def test_scenario_recovery_expected(
    run: dict[str, Any], key: str
) -> None:
    s = run["scenarios"][key]
    rt = s["recovery_time_ms"]
    if RECOVERY_MEDIANS[key] is None:
        assert rt is None
        assert s["recovery_latency_ms"] is None
    else:
        assert rt is not None
        assert rt["median"] == RECOVERY_MEDIANS[key]
        assert rt["min"] == rt["max"] == RECOVERY_MEDIANS[key]
        lat = s["recovery_latency_ms"]
        assert lat is not None
        assert lat["median"] == 300


@pytest.mark.parametrize("key", SCENARIO_ORDER)
def test_scenario_domains_expected(
    run: dict[str, Any], key: str
) -> None:
    s = run["scenarios"][key]
    spec = SCENARIOS_BY_KEY[key]
    if spec.limitation:
        assert s["affected_domains"] == []
        assert s["blast_radius"] == 0
        assert s["leak_copies_flt"] > 0
    else:
        assert s["affected_domains"] == [spec.domain]
        assert s["blast_radius"] == 1
        if key == "verify_fail_threshold_ignored":
            assert s["fault_counts_total"] == {key: 400}
            assert s["event_count_total"] == 400
            assert s["last_event_time_ms"] == 9840
        else:
            assert s["fault_counts_total"] == {key: 200}
            assert s["event_count_total"] == 200
            assert s["last_event_time_ms"] == FIRST_DETECTIONS[key]


def test_scenario_fault_windows(run: dict[str, Any]) -> None:
    for spec in M.SCENARIOS:
        s = run["scenarios"][spec.key]
        assert s["fault_start_ms"] == spec.fault_start_ms
        assert s["fault_end_ms"] == spec.fault_end_ms
        assert s["limitation"] is spec.limitation
        assert s["switch"] == spec.switch
        assert s["domain"] == spec.domain
        assert s["label"] == spec.label
        assert s["description"] == spec.description


def test_scenario_digests_uniform(run: dict[str, Any]) -> None:
    digests = {
        run["scenarios"][k]["state_digest_end"]
        for k in SCENARIO_ORDER
    }
    assert len(digests) == 1
    assert next(iter(digests)) == "c91e7fa5560a77b6"


def test_scenario_control_runs_have_no_events(run: dict[str, Any]) -> None:
    for spec in M.SCENARIOS:
        controls = [
            M.run_control(
                spec,
                M._trial_seed(BASE_SEED, 0, trial),
                trial,
            )
            for trial in range(3)
        ]
        assert all(c["event_count"] == 0 for c in controls)
        assert all(c["state_converged_end"] for c in controls)


def test_scenario_trial_isolation_sample() -> None:
    spec = SCENARIOS_BY_KEY["key_expired_frame_accepted"]
    seed = M._trial_seed(BASE_SEED, 4, 7)
    raw = M.run_trial(spec, seed, 7)
    assert raw["injected"] is True
    assert raw["trial"] == 7
    assert raw["seen_reasons"] == ["key_expired_frame_accepted"]
    assert raw["fault_counts"] == {"key_expired_frame_accepted": 1}
    assert raw["first_event_time_ms"] == 4400
    assert raw["recovery_time_ms"] == 4700
    assert raw["affected_domains"] == ["KEY"]


# ── 벡터 · 추적 · 재현 ───────────────────────────────────────────────────────


def test_seed_vectors(run: dict[str, Any]) -> None:
    vec = run["vectors"]["seeds"]
    assert vec["base_seed"] == "20261246"
    assert vec["seed_for_0"] == "7498159C96819B0C"
    assert vec["seed_for_1"] == "165499F289E56B77"
    assert vec["key_epoch0_prefix"] == "0AA7276B74095D4A"
    assert vec["key_epoch1_prefix"] == "BB770F1D1072C1ED"
    assert vec["key_epoch2_prefix"] == "DD9085B344C95F50"
    assert vec["fv_sample"] == "0001021234"
    assert vec["mac_sample"] == "A6E650"
    assert vec["sync_mac_sample"] == "F83D6C"


def test_policy_vector(run: dict[str, Any]) -> None:
    p = run["vectors"]["policy"]
    assert p["mac"] == "HMAC-SHA256"
    assert p["mac_bits"] == 24
    assert p["mac_hex_bytes"] == 3
    assert p["domain_tags"] == ["AUTH_PDU", "FV_SYNC", "GENERIC"]
    assert p["key_epochs"] == [0, 1, 2]
    assert p["key_ids"] == {"0": 16, "1": 17, "2": 18}
    assert p["freshness_window"] == 4
    assert p["resync_window"] == 12
    assert p["verify_fail_threshold"] == 3
    assert p["verify_lockout_ms"] == 480
    assert p["max_build_attempts"] == 4
    assert p["key_grace_ms"] == 400
    assert p["auth_can_id"] == "0x180"
    assert p["fv_sync_can_id"] == "0x7F0"
    assert p["statuses"] == list(STATUS_ORDER)
    assert p["domains"] == list(DOMAIN_ORDER)


def test_probe_vector_count_and_names(run: dict[str, Any]) -> None:
    probes = run["vectors"]["probe_vectors"]
    assert len(probes) == 27
    names = [p["name"] for p in probes]
    assert len(names) == len(set(names))
    assert probes[0] == {
        "name": "fv_pack_sample",
        "req": "FV(1,2,0x1234).pack",
        "resp": "0001021234",
    }


PROBE_EXPECT = {
    "mac_sample_auth": "A6E650",
    "sync_mac_sample": "F83D6C",
    "first_frame_accept": STATUS_ACCEPTED,
    "duplicate_rejected": STATUS_REJECT_REPLAY_DUPLICATE,
    "older_rejected": STATUS_REJECT_REPLAY_OLD,
    "fv_gap_rejected": STATUS_REJECT_FV_GAP,
    "bad_mac_rejected": STATUS_REJECT_MAC_INVALID,
    "short_mac_rejected": STATUS_REJECT_LENGTH_MISMATCH,
    "lockout_rejects_valid": STATUS_REJECT_LOCKOUT,
    "lockout_expires_accept": STATUS_ACCEPTED,
    "grace_epoch_accept": STATUS_ACCEPTED,
    "expired_epoch_reject": STATUS_REJECT_KEY_EXPIRED,
    "active_epoch_accept": STATUS_ACCEPTED,
    "resync_within_window_accept": STATUS_RESYNC_ACCEPTED,
    "resync_beyond_window_reject": STATUS_RESYNC_REJECTED_OUT_OF_WINDOW,
    "resync_rollback_reject": STATUS_RESYNC_REJECTED_ROLLBACK,
    "build_4_attempts_built": STATUS_BUILT,
    "build_5_attempts_exhausted": STATUS_BUILD_BUDGET_EXHAUSTED,
    "builder_ignored_budget_built": STATUS_BUILT,
    "generic_domain_rejected": STATUS_REJECT_MAC_INVALID,
    "auth_domain_accept": STATUS_ACCEPTED,
    "no_fv_binding_rejected": STATUS_REJECT_MAC_INVALID,
    "prefix_only_mac_rejected": STATUS_REJECT_MAC_INVALID,
}


@pytest.mark.parametrize(("name", "resp"), sorted(PROBE_EXPECT.items()))
def test_probe_expected(
    run: dict[str, Any], name: str, resp: str
) -> None:
    probes = {
        p["name"]: p["resp"]
        for p in run["vectors"]["probe_vectors"]
    }
    assert probes[name] == resp


def test_trace_vector(run: dict[str, Any]) -> None:
    tr = run["vectors"]["trace"]
    assert tr["scenario"] == "resync_beyond_window_accepted"
    assert tr["seed"] == 14590797958256889446
    assert tr["first_phase"] == "nominal_secure_flow"
    assert tr["first_req"] == "V_FRESH -> ref=ACCEPTED flt=ACCEPTED"
    assert tr["first_fault"] == "resync_beyond_window_accepted"
    assert tr["event_count"] == 166
    assert tr["kinds"] == {"fault": 1, "phase": 15, "step": 150}
    assert tr["fault_events"] == 1
    assert tr["first_event_time_ms"] == 2800
    assert tr["recovery_time_ms"] == 3100
    assert tr["recovery_latency_ms"] == 300
    assert tr["state_digest_end"] == "c91e7fa5560a77b6"
    assert len(tr["events"]) == 166
    assert all({"t", "kind", "detail"} <= set(ev) for ev in tr["events"])


def test_replay_vector(run: dict[str, Any]) -> None:
    rep = run["vectors"]["replay"]
    assert rep["scenario"] == "resync_beyond_window_accepted"
    assert rep["seed"] == 14590797958256889446
    assert rep["digest_a"] == rep["digest_b"] == "c91e7fa5560a77b6"
    assert rep["match"] is True


def test_wilson_vector(run: dict[str, Any]) -> None:
    w = run["vectors"]["wilson"]
    assert w["zero_n600"] == [0.0, 0.6362]
    assert w["zero_n200"] == [0.0, 1.8845]
    assert w["full_n200"] == [98.1155, 100.0]
    assert w["n180_n200"] == [85.0594, 93.433]
    assert w["zero_n3000"] == [0.0, 0.1279]
    assert w["full_target"] == [99.863, 100.0]
    assert w["zero_n2800"] == [0.0, 0.137]


# ── 게이트 ───────────────────────────────────────────────────────────────────


def test_gate_all_checks_pass(
    run: dict[str, Any], checks: list[dict[str, Any]]
) -> None:
    assert len(checks) == 1846
    failed = [c["id"] for c in checks if not c["ok"]]
    assert failed == []
    assert all(c["ok"] for c in checks)
    assert len({c["id"] for c in checks}) == len(checks)
    assert run["totals"]["detected"] == 2800


def test_gate_group_counts(checks: list[dict[str, Any]]) -> None:
    groups = G._group_summary(checks)
    assert groups == {
        "model": {"total": 157, "passed": 157},
        "normal": {"total": 161, "passed": 161},
        "scenario": {"total": 254, "passed": 254},
        "contract": {"total": 1242, "passed": 1242},
        "replay": {"total": 32, "passed": 32},
    }


def test_gate_contracts_locked() -> None:
    assert G.META_CONTRACT["title"] == MD.TITLE
    assert G.META_CONTRACT["base_seed"] == 20261246
    assert G.META_CONTRACT["scenario_order"] == list(SCENARIO_ORDER)
    assert G.TRACE_EVENT_COUNT == 166
    assert G.TRACE_SEED == 14590797958256889446
    assert G.TOTALS_CONTRACT["detected"] == 2800
    assert G.TOTALS_CONTRACT["control_trials"] == 3000
    assert len(G.SCENARIO_CONTRACT) == 15
    assert len(G.SCENARIO_DIGESTS) == 15


def test_gate_detects_tampered_totals(
    run: dict[str, Any],
) -> None:
    tampered = {
        **run,
        "totals": {**run["totals"], "detected": 2799},
    }
    checks = G.evaluate(tampered)
    failed = [c["id"] for c in checks if not c["ok"]]
    assert failed
    assert any("detected" in cid for cid in failed)


def test_gate_detects_tampered_scenario(
    run: dict[str, Any],
) -> None:
    scenarios = {
        **run["scenarios"],
        "key_expired_frame_accepted": {
            **run["scenarios"]["key_expired_frame_accepted"],
            "first_detection_time_ms": 4410,
        },
    }
    tampered = {**run, "scenarios": scenarios}
    checks = G.evaluate(tampered)
    failed = [c["id"] for c in checks if not c["ok"]]
    assert failed
    assert any("key_expired_frame_accepted" in cid for cid in failed)
    assert any("first_detection_time_ms" in cid for cid in failed)


def test_gate_detects_tampered_probe(run: dict[str, Any]) -> None:
    probes = [dict(p) for p in run["vectors"]["probe_vectors"]]
    probes[0]["resp"] = "DEADBEEF"
    vectors = {**run["vectors"], "probe_vectors": probes}
    tampered = {**run, "vectors": vectors}
    checks = G.evaluate(tampered)
    failed = [c["id"] for c in checks if not c["ok"]]
    assert any("probes[0].resp" in cid for cid in failed)


def test_gate_render_text_smoke(
    run: dict[str, Any], checks: list[dict[str, Any]]
) -> None:
    passed = sum(1 for c in checks if c["ok"])
    gate = {
        "scenario_order": run["scenario_order"],
        "scenarios": run["scenarios"],
        "normal": run["normal"],
        "totals": run["totals"],
        "checks": checks,
        "summary": {
            "passed": passed,
            "total": len(checks),
            "failed": len(checks) - passed,
            "verdict": "PASS",
            "exit_code": 0,
            "groups": G._group_summary(checks),
        },
    }
    text = G.render_text(gate)
    assert "PASS (1846/1846)" in text
    assert "| replay_old_frame_accepted | 200/200 |" in text
    assert "탐지 2800/2800 (100.0 %)" in text
    assert "한계 0/200" in text
