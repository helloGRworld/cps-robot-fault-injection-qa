"""차량 SW QA #26 — DoIP 라우팅 활성화·논리 주소·KeepAlive 단위 테스트.

모델(소켓 5칸 · 등록 정원 4칸 · 라우팅 활성화 응답 코드 · 진단 메시지 라우팅 ·
Alive Check 타이머 · 결함 스위치 15종 · 감독관), 시뮬레이션(15구간 300스텝 ·
정상 3갈래 · 시나리오 14종 + 한계 1종 · 대조), 게이트(2,230검사)를 확인한다.
"""

from __future__ import annotations

import copy
from typing import Any

import pytest

from experiments.vehicle_sw.doip_routing import doip_model as MD
from experiments.vehicle_sw.doip_routing import doip_sim as M
from experiments.vehicle_sw.doip_routing import gate_doip26 as G
from experiments.vehicle_sw.doip_routing.doip_model import (
    ALIVE_TIMEOUT_MS,
    ANOMALY_LATCH_MS,
    BASE_SEED,
    BROADCAST_ADDRESS,
    DEFAULT_TRIALS,
    DOMAIN_ORDER,
    ECU_TARGETS,
    EMPTY_FAULTS,
    FAULT_DOMAINS,
    FAULT_SWITCHES,
    GENERAL_IDLE_MS,
    IDLE_ALIVE_MS,
    LIMITATION_KEY,
    MAX_REGISTRATIONS,
    MAX_SOCKETS,
    OP_IDLE,
    OP_KINDS,
    OP_RESET,
    PHASE_STEPS,
    SCENARIO_ORDER,
    SOCK_ACTIVATED,
    SOCK_CLOSED,
    SOCK_CONNECTED,
    STEP_MS,
    TOTAL_MS,
    TOTAL_STEPS,
    UNCLASSIFIED_REASON,
    UNKNOWN_SOURCE_ADDRESS,
    UNKNOWN_TARGET,
    UNSUPPORTED_ACTIVATOR,
    Gateway,
    RoutingMonitor,
    SplitMix64,
    classify_mismatch,
    format_probe,
    format_view,
    is_tester_address,
    pick_message_id,
    seed_for,
    wilson_interval_pct,
)

T1, T2, T3, T4, T5 = MD.TESTER_ADDRESSES
TARGET_KEYS = [s.key for s in M.SCENARIOS if not s.limitation]
LIMITATION_KEYS = [s.key for s in M.SCENARIOS if s.limitation]
SCENARIOS_BY_KEY = {s.key: s for s in M.SCENARIOS}
PROBE_MID = 0x1A


def _gw(
    steps: list[tuple[int, tuple[str, int, int, int, int]]],
    faults: tuple[str, ...] = (),
) -> Gateway:
    gw = Gateway()
    gw.faults = frozenset(faults)
    for t_ms, op in steps:
        filled = op
        if op[0] == "DIAG":
            filled = ("DIAG", op[1], op[2], op[3], PROBE_MID)
        gw.step(filled, t_ms)
    return gw


def _probe(
    steps: list[tuple[int, tuple[str, int, int, int, int]]],
    faults: tuple[str, ...] = (),
) -> str:
    _gateway, detail = M._probe_run(steps, faults)
    return detail


@pytest.fixture(scope="module")
def run() -> dict[str, Any]:
    return M.run_experiment()


@pytest.fixture(scope="module")
def checks(run: dict[str, Any]) -> list[dict[str, Any]]:
    return G.evaluate(run)


# ── 결정론 PRNG · 시드 · Wilson ──────────────────────────────────────────────


def test_splitmix_known_vector() -> None:
    assert SplitMix64(0).next_u64() == 0xE220A8397B1DCDAF


def test_splitmix_deterministic() -> None:
    a = SplitMix64(7)
    b = SplitMix64(7)
    assert a.next_u64() == b.next_u64()
    assert a.next_u64() == b.next_u64()


def test_seed_for_vectors() -> None:
    assert f"{seed_for(BASE_SEED, 0):016X}" == "EDAB50F45277347B"
    assert f"{seed_for(BASE_SEED, 1):016X}" == "36EE35FA1DF8F7E5"


def test_seed_for_distinct() -> None:
    assert seed_for(BASE_SEED, 0) != seed_for(BASE_SEED, 1)
    assert seed_for(BASE_SEED, 5) != seed_for(BASE_SEED, 6)


def test_pick_message_id_range() -> None:
    for slot in range(100):
        value = pick_message_id(BASE_SEED, slot)
        assert 1 <= value <= MD.MESSAGE_POOL_SIZE


def test_pick_message_id_vectors() -> None:
    trace_seed = M._trial_seed(BASE_SEED, 3, 0)
    assert [pick_message_id(trace_seed, s) for s in (0, 8, 68)] == [27, 22, 6]
    assert [pick_message_id(BASE_SEED, s) for s in (0, 1, 2)] == [28, 6, 5]


def test_pick_message_id_deterministic() -> None:
    assert pick_message_id(12345, 7) == pick_message_id(12345, 7)


@pytest.mark.parametrize(
    ("successes", "total", "expected"),
    [
        (0, 600, (0.0, 0.6362)),
        (0, 200, (0.0, 1.8845)),
        (200, 200, (98.1155, 100.0)),
        (180, 200, (85.0594, 93.433)),
        (0, 3000, (0.0, 0.1279)),
        (0, 2800, (0.0, 0.137)),
        (2800, 2800, (99.863, 100.0)),
        (0, 3800, (0.0, 0.101)),
    ],
)
def test_wilson_interval(
    successes: int, total: int, expected: tuple[float, float]
) -> None:
    assert wilson_interval_pct(successes, total) == expected


# ── 상수 · 타임라인 ──────────────────────────────────────────────────────────


def test_module_constants() -> None:
    assert MD.MODULE_NUMBER == 26
    assert BASE_SEED == 20261249
    assert DEFAULT_TRIALS == 200
    assert MAX_SOCKETS == 5
    assert MAX_REGISTRATIONS == 4
    assert IDLE_ALIVE_MS == 900
    assert ALIVE_TIMEOUT_MS == 300
    assert GENERAL_IDLE_MS == 1500
    assert ANOMALY_LATCH_MS == 300
    assert PHASE_STEPS == 20
    assert TOTAL_STEPS == 300
    assert TOTAL_MS == 30000
    assert STEP_MS == 100


def test_title_shape() -> None:
    title = MD.TITLE
    assert 35 <= len(title) <= 48
    assert "[" not in title and "]" not in title
    assert "DoIP" in title and "KeepAlive" in title


def test_scenario_order_shape() -> None:
    assert len(SCENARIO_ORDER) == 15
    assert list(SCENARIO_ORDER) == [s.key for s in M.SCENARIOS]
    assert SCENARIO_ORDER[-1] == LIMITATION_KEY
    assert len(FAULT_DOMAINS) == 14
    assert all(k in FAULT_DOMAINS for k in SCENARIO_ORDER[:-1])


def test_domain_order_covers_fault_domains() -> None:
    assert len(DOMAIN_ORDER) == 6
    assert set(FAULT_DOMAINS.values()) == set(DOMAIN_ORDER)
    assert all(s.domain in DOMAIN_ORDER for s in M.SCENARIOS[:-1])


def test_fault_switches() -> None:
    assert len(FAULT_SWITCHES) == 15
    assert LIMITATION_KEY in FAULT_SWITCHES
    assert len(set(FAULT_SWITCHES)) == 15


def test_is_tester_address_bounds() -> None:
    assert is_tester_address(0x0E00) is True
    assert is_tester_address(0x0EFF) is True
    assert is_tester_address(0x0E80) is True
    assert is_tester_address(0x0DFF) is False
    assert is_tester_address(0x0F00) is False


def test_op_kinds() -> None:
    assert len(OP_KINDS) == 7
    assert OP_IDLE in OP_KINDS and OP_RESET in OP_KINDS


def test_timeline_shape() -> None:
    assert len(M.STEPS) == TOTAL_STEPS
    for i, step in enumerate(M.STEPS):
        assert step.index == i
        assert step.t_ms == i * STEP_MS
        assert step.offset == i % PHASE_STEPS
    phases = [s.phase for s in M.STEPS]
    assert len(set(phases)) == 15
    assert all(phases.count(k) == PHASE_STEPS for k in SCENARIO_ORDER)


def test_timeline_phase_boundaries() -> None:
    for step in M.STEPS:
        if step.offset == 0 or step.offset == 15:
            assert step.op[0] == OP_RESET
        else:
            assert step.op[0] != OP_RESET


def test_scenario_windows() -> None:
    for spec in M.SCENARIOS:
        base = M.PHASE_BASE_MS[spec.key]
        assert spec.fault_start_ms == base + 800
        assert spec.fault_end_ms == base + 1500
        assert M._expected_reasons(spec) == [spec.switch]
        if spec.limitation:
            assert spec.domain == "—"
            assert M._expected_domains(spec) == []
        else:
            assert M._expected_domains(spec) == [FAULT_DOMAINS[spec.key]]


def test_limitation_has_no_domain() -> None:
    assert LIMITATION_KEY not in FAULT_DOMAINS
    assert len(LIMITATION_KEYS) == 1


# ── 가상 게이트웨이 — 라우팅 활성화 ──────────────────────────────────────────


def test_connect_then_activation_success() -> None:
    gw = _gw([(0, M._conn(1)), (100, M._act(1, T1))])
    assert gw.outputs == ["ACT_RSP s1 rc=10"]
    assert gw.registrations == {T1: 1}
    assert gw.sockets[1].state == SOCK_ACTIVATED
    assert gw.counters["act_ok"] == 1


def test_reactivate_same_sa_idempotent() -> None:
    gw = _gw(
        [
            (0, M._conn(1)),
            (100, M._act(1, T1)),
            (200, M._act(1, T1)),
        ]
    )
    assert gw.outputs == ["ACT_RSP s1 rc=10"]
    assert gw.registrations == {T1: 1}
    assert gw.counters["act_ok"] == 2


def test_unknown_sa_activation_denied() -> None:
    gw = _gw(
        [(0, M._conn(1)), (100, M._act(1, UNKNOWN_SOURCE_ADDRESS))]
    )
    assert gw.outputs == ["ACT_RSP s1 rc=06"]
    assert gw.registrations == {}
    assert gw.counters["act_denied"] == 1


def test_low_boundary_denied() -> None:
    gw = _gw([(0, M._conn(1)), (100, M._act(1, 0x0DFF))])
    assert gw.outputs == ["ACT_RSP s1 rc=06"]


def test_high_boundary_denied() -> None:
    gw = _gw([(0, M._conn(1)), (100, M._act(1, 0x0F01))])
    assert gw.outputs == ["ACT_RSP s1 rc=06"]


def test_min_tester_ok() -> None:
    gw = _gw([(0, M._conn(1)), (100, M._act(1, 0x0E00))])
    assert gw.outputs == ["ACT_RSP s1 rc=10"]
    assert gw.registrations == {0x0E00: 1}


def test_max_tester_ok() -> None:
    gw = _gw([(0, M._conn(1)), (100, M._act(1, 0x0EFF))])
    assert gw.outputs == ["ACT_RSP s1 rc=10"]
    assert gw.registrations == {0x0EFF: 1}


def test_unsupported_activator_denied() -> None:
    gw = _gw(
        [(0, M._conn(1)), (100, M._act(1, T1, UNSUPPORTED_ACTIVATOR))]
    )
    assert gw.outputs == ["ACT_RSP s1 rc=0C"]
    assert gw.registrations == {}


def test_central_activator_ok() -> None:
    gw = _gw([(0, M._conn(1)), (100, M._act(1, T1, MD.CENTRAL_ACTIVATOR))])
    assert gw.outputs == ["ACT_RSP s1 rc=10"]
    assert gw.registrations == {T1: 1}


def test_sa_change_on_active_socket_denied() -> None:
    gw = _gw(
        [
            (0, M._conn(1)),
            (100, M._act(1, T1)),
            (200, M._act(1, T2)),
        ]
    )
    assert gw.outputs == ["ACT_RSP s1 rc=08"]
    assert gw.registrations == {T1: 1}
    assert gw.sockets[1].registered_sa == T1


def test_duplicate_sa_other_socket_denied() -> None:
    gw = _gw(
        [
            (0, M._conn(1)),
            (100, M._act(1, T1)),
            (200, M._conn(2)),
            (300, M._act(2, T1)),
        ]
    )
    assert gw.outputs == ["ACT_RSP s2 rc=09"]
    assert gw.registrations == {T1: 1}
    assert gw.sockets[2].state == SOCK_CONNECTED


def test_capacity_four_ok_fifth_denied() -> None:
    steps: list[tuple[int, Any]] = []
    for i, sa in enumerate((T1, T2, T3, T4, T5)):
        steps.append((200 * i, M._conn(i + 1)))
        steps.append((200 * i + 100, M._act(i + 1, sa)))
    gw = _gw(steps)
    assert gw.outputs == ["ACT_RSP s5 rc=07"]
    assert len(gw.registrations) == 4
    assert T5 not in gw.registrations


def test_capacity_freed_after_close() -> None:
    steps: list[tuple[int, Any]] = []
    for i, sa in enumerate((T1, T2, T3, T4)):
        steps.append((200 * i, M._conn(i + 1)))
        steps.append((200 * i + 100, M._act(i + 1, sa)))
    steps.append((900, M._close(1)))
    steps.append((1000, M._conn(5)))
    steps.append((1100, M._act(5, T5)))
    gw = _gw(steps)
    assert gw.outputs == ["ACT_RSP s5 rc=10"]
    assert gw.registrations[T5] == 5
    assert T1 not in gw.registrations


def test_activation_on_closed_socket_noop() -> None:
    gw = _gw([(100, M._act(1, T1))])
    assert gw.outputs == []
    assert gw.registrations == {}


def test_activation_after_tester_close() -> None:
    gw = _gw(
        [
            (0, M._conn(1)),
            (100, M._act(1, T1)),
            (200, M._close(1)),
            (300, M._conn(3)),
            (400, M._act(3, T1)),
        ]
    )
    assert gw.outputs == ["ACT_RSP s3 rc=10"]
    assert gw.registrations == {T1: 3}


def test_registrations_match_active_sockets() -> None:
    gw = _gw(
        [
            (0, M._conn(1)),
            (100, M._act(1, T1)),
            (200, M._conn(2)),
            (300, M._act(2, T2)),
        ]
    )
    active = [
        e.socket_id
        for e in gw.sockets[1:]
        if e.state == SOCK_ACTIVATED
    ]
    assert sorted(gw.registrations.values()) == active


# ── 가상 게이트웨이 — 진단 메시지 라우팅 ─────────────────────────────────────


def test_diag_forward_single() -> None:
    gw = _gw(
        [
            (0, M._conn(1)),
            (100, M._act(1, T1)),
            (200, M._diag(1, T1, ECU_TARGETS[0])),
        ]
    )
    assert gw.outputs == ["ACK 00", "FWD 0001:1A"]
    assert gw.counters["diag_ok"] == 1
    assert gw.counters["fwd"] == 1


def test_diag_broadcast_three_targets() -> None:
    gw = _gw(
        [
            (0, M._conn(1)),
            (100, M._act(1, T1)),
            (200, M._diag(1, T1, BROADCAST_ADDRESS)),
        ]
    )
    assert gw.outputs == [
        "ACK 00",
        "FWD 0001:1A",
        "FWD 0002:1A",
        "FWD 0003:1A",
    ]
    assert gw.counters["fwd"] == 3


def test_diag_unknown_target_nack() -> None:
    gw = _gw(
        [
            (0, M._conn(1)),
            (100, M._act(1, T1)),
            (200, M._diag(1, T1, UNKNOWN_TARGET)),
        ]
    )
    assert gw.outputs == ["NACK 03"]
    assert gw.counters["diag_nack"] == 1


def test_diag_unactivated_socket_nack() -> None:
    gw = _gw([(0, M._conn(1)), (100, M._diag(1, T1, ECU_TARGETS[0]))])
    assert gw.outputs == ["NACK 02"]


def test_diag_source_mismatch_nack() -> None:
    gw = _gw(
        [
            (0, M._conn(1)),
            (100, M._act(1, T1)),
            (200, M._diag(1, T2, ECU_TARGETS[0])),
        ]
    )
    assert gw.outputs == ["NACK 02"]


def test_diag_on_closed_socket_nack() -> None:
    gw = _gw([(100, M._diag(1, T1, ECU_TARGETS[0]))])
    assert gw.outputs == ["NACK 02"]


def test_diag_fault_unactivated_forwarded() -> None:
    detail = _probe(
        [(0, M._conn(1)), (100, M._diag(1, T1, ECU_TARGETS[0]))],
        faults=("unactivated_socket_diag_forwarded",),
    )
    assert detail == "ACK 00+FWD 0001:1A | reg -"


def test_diag_fault_source_mismatch_forwarded() -> None:
    detail = _probe(
        [
            (0, M._conn(1)),
            (100, M._act(1, T1)),
            (200, M._diag(1, T2, ECU_TARGETS[0])),
        ],
        faults=("source_sa_mismatch_forwarded",),
    )
    assert detail == "ACK 00+FWD 0001:1A | reg 0E00>1"


def test_diag_fault_unknown_target_forwarded() -> None:
    detail = _probe(
        [
            (0, M._conn(1)),
            (100, M._act(1, T1)),
            (200, M._diag(1, T1, UNKNOWN_TARGET)),
        ],
        faults=("unknown_target_forwarded",),
    )
    assert detail == "ACK 00+FWD 0001:1A | reg 0E00>1"


def test_diag_fault_broadcast_single_fanout() -> None:
    detail = _probe(
        [
            (0, M._conn(1)),
            (100, M._act(1, T1)),
            (200, M._diag(1, T1, BROADCAST_ADDRESS)),
        ],
        faults=("broadcast_not_fanned_out",),
    )
    assert detail == "ACK 00+FWD 0003:1A | reg 0E00>1"


def test_diag_fault_positive_ack_missing() -> None:
    detail = _probe(
        [
            (0, M._conn(1)),
            (100, M._act(1, T1)),
            (200, M._diag(1, T1, ECU_TARGETS[1])),
        ],
        faults=("positive_ack_missing",),
    )
    assert detail == "FWD 0002:1A | reg 0E00>1"


def test_diag_updates_last_tester_time() -> None:
    gw = _gw(
        [
            (0, M._conn(1)),
            (100, M._act(1, T1)),
            (300, M._diag(1, T1, ECU_TARGETS[0])),
        ]
    )
    assert gw.sockets[1].last_tester_t == 300


# ── 가상 게이트웨이 — Alive Check · KeepAlive ────────────────────────────────


def test_alive_check_sent_at_idle_threshold() -> None:
    gw = _gw(
        [(0, M._conn(1)), (100, M._act(1, T1)), (999, M._IDLE)]
    )
    assert "ALIVE_REQ s1" not in gw.outputs
    gw2 = _gw(
        [(0, M._conn(1)), (100, M._act(1, T1)), (1000, M._IDLE)]
    )
    assert gw2.outputs == ["ALIVE_REQ s1"]
    assert gw2.sockets[1].alive_outstanding is True
    assert gw2.counters["alive_req"] == 1


def test_alive_check_not_sent_before_threshold() -> None:
    gw = _gw(
        [
            (0, M._conn(1)),
            (100, M._act(1, T1)),
            *[(t, M._IDLE) for t in range(200, 900, 100)],
        ]
    )
    assert gw.counters["alive_req"] == 0
    assert gw.sockets[1].alive_outstanding is False


def test_alive_check_valid_response_refreshes() -> None:
    steps = [
        (0, M._conn(1)),
        (100, M._act(1, T1)),
        *[(t, M._IDLE) for t in range(200, 1000, 100)],
        (1000, M._IDLE),
        (1100, M._alive(1, T1)),
        *[(t, M._IDLE) for t in range(1200, 2000, 100)],
    ]
    gw = _gw(steps)
    assert gw.sockets[1].state == SOCK_ACTIVATED
    assert gw.sockets[1].alive_outstanding is False
    assert gw.counters["alive_ok"] == 1
    assert gw.counters["alive_req"] == 1
    assert gw.counters["closed_alive_timeout"] == 0


def test_alive_check_timeout_closes_at_300() -> None:
    steps = [
        (0, M._conn(1)),
        (100, M._act(1, T1)),
        *[(t, M._IDLE) for t in range(200, 1400, 100)],
    ]
    gw = _gw(steps)
    assert gw.sockets[1].state == SOCK_CLOSED
    assert gw.registrations == {}
    assert gw.outputs == ["CLOSE s1"]
    assert gw.counters["closed_alive_timeout"] == 1


def test_alive_check_timeout_releases_registration() -> None:
    steps = [
        (0, M._conn(1)),
        (100, M._act(1, T1)),
        *[(t, M._IDLE) for t in range(200, 1300, 100)],
        (1300, M._conn(2)),
        (1400, M._act(2, T1)),
    ]
    gw = _gw(steps)
    assert gw.outputs == ["ACT_RSP s2 rc=10"]
    assert gw.registrations == {T1: 2}


def test_alive_check_wrong_sa_closes() -> None:
    steps = [
        (0, M._conn(1)),
        (100, M._act(1, T1)),
        *[(t, M._IDLE) for t in range(200, 1000, 100)],
        (1000, M._IDLE),
        (1100, M._alive(1, T2)),
    ]
    gw = _gw(steps)
    assert gw.outputs == ["CLOSE s1"]
    assert gw.sockets[1].state == SOCK_CLOSED
    assert gw.registrations == {}
    assert gw.counters["alive_bad_sa"] == 1
    assert gw.counters["closed_bad_sa"] == 1


def test_connected_idle_closes_at_general_timeout() -> None:
    gw = _gw([(0, M._conn(1)), (1499, M._IDLE)])
    assert gw.sockets[1].state == SOCK_CONNECTED
    gw2 = _gw([(0, M._conn(1)), (1500, M._IDLE)])
    assert gw2.sockets[1].state == SOCK_CLOSED
    assert gw2.outputs == ["CLOSE s1"]
    assert gw2.counters["closed_idle"] == 1


def test_alive_check_repeats_after_response() -> None:
    steps = [
        (0, M._conn(1)),
        (100, M._act(1, T1)),
        *[(t, M._IDLE) for t in range(200, 1000, 100)],
        (1000, M._IDLE),
        (1100, M._alive(1, T1)),
        *[(t, M._IDLE) for t in range(1200, 2000, 100)],
        (2000, M._IDLE),
    ]
    gw = _gw(steps)
    assert gw.counters["alive_req"] == 2
    assert gw.sockets[1].state == SOCK_ACTIVATED


def test_fault_alive_check_not_sent() -> None:
    steps = [
        (0, M._conn(1)),
        (100, M._act(1, T1)),
        *[(t, M._IDLE) for t in range(200, 1100, 100)],
    ]
    gw = _gw(steps, faults=("alive_check_not_sent",))
    assert gw.counters["alive_req"] == 0
    assert gw.sockets[1].alive_outstanding is False
    assert gw.counters["alive_suppressed"] >= 1


def test_fault_alive_timeout_ignored() -> None:
    steps = [
        (0, M._conn(1)),
        (100, M._act(1, T1)),
        *[(t, M._IDLE) for t in range(200, 1400, 100)],
    ]
    gw = _gw(steps, faults=("alive_check_timeout_ignored",))
    assert gw.sockets[1].state == SOCK_ACTIVATED
    assert gw.registrations == {T1: 1}
    assert gw.counters["alive_timeout_ignored"] == 1
    assert gw.counters["closed_alive_timeout"] == 0


def test_fault_alive_wrong_sa_accepted() -> None:
    steps = [
        (0, M._conn(1)),
        (100, M._act(1, T1)),
        *[(t, M._IDLE) for t in range(200, 1000, 100)],
        (1000, M._IDLE),
        (1100, M._alive(1, T2)),
    ]
    gw = _gw(steps, faults=("alive_check_wrong_sa_accepted",))
    assert gw.outputs == []
    assert gw.sockets[1].state == SOCK_ACTIVATED
    assert gw.registrations == {T1: 1}
    assert gw.counters["alive_ok"] == 1
    assert gw.counters["alive_bad_sa"] == 0


def test_alive_response_without_outstanding_ignored() -> None:
    gw = _gw(
        [
            (0, M._conn(1)),
            (100, M._act(1, T1)),
            (200, M._alive(1, T1)),
        ]
    )
    assert gw.outputs == []
    assert gw.counters["alive_ok"] == 0


# ── 가상 게이트웨이 — 닫힌 소켓 등록 표 누수 ─────────────────────────────────


def test_fault_close_leaks_registration() -> None:
    gw = _gw(
        [(0, M._conn(1)), (100, M._act(1, T1)), (200, M._close(1))],
        faults=("closed_socket_registration_leaked",),
    )
    assert gw.sockets[1].state == SOCK_CLOSED
    assert gw.registrations == {T1: 1}
    assert gw.counters["leak_kept"] == 1
    assert gw.counters["closed_tester"] == 1


def test_leaked_registration_blocks_same_sa() -> None:
    gw = _gw(
        [
            (0, M._conn(1)),
            (100, M._act(1, T1)),
            (200, M._close(1)),
            (300, M._conn(3)),
            (400, M._act(3, T1)),
        ],
        faults=("closed_socket_registration_leaked",),
    )
    assert gw.outputs == ["ACT_RSP s3 rc=09"]
    assert gw.sockets[3].state == SOCK_CONNECTED


def test_normal_close_allows_same_sa() -> None:
    detail = _probe(
        [
            (0, M._conn(1)),
            (100, M._act(1, T1)),
            (200, M._close(1)),
            (300, M._conn(3)),
            (400, M._act(3, T1)),
        ]
    )
    assert detail == "ACT_RSP s3 rc=10 | reg 0E00>3"


def test_reset_clears_leak_and_state() -> None:
    gw = _gw(
        [
            (0, M._conn(1)),
            (100, M._act(1, T1)),
            (200, M._close(1)),
            (300, M._conn(2)),
            (400, M._act(2, T2)),
        ],
        faults=("closed_socket_registration_leaked",),
    )
    assert len(gw.registrations) == 2
    gw.step(M._RESET, 500)
    assert gw.registrations == {}
    assert gw.counters["resets"] == 1


# ── 결함 스위치 — 활성화 계열 ────────────────────────────────────────────────


def test_fault_unknown_sa_activation_accepted() -> None:
    detail = _probe(
        [(0, M._conn(1)), (100, M._act(1, UNKNOWN_SOURCE_ADDRESS))],
        faults=("unknown_sa_activation_accepted",),
    )
    assert detail == "ACT_RSP s1 rc=10 | reg 0F00>1"


def test_fault_unsupported_activator_type_accepted() -> None:
    detail = _probe(
        [(0, M._conn(1)), (100, M._act(1, T1, UNSUPPORTED_ACTIVATOR))],
        faults=("unsupported_activator_type_accepted",),
    )
    assert detail == "ACT_RSP s1 rc=10 | reg 0E00>1"


def test_fault_sa_change_accepted() -> None:
    detail = _probe(
        [
            (0, M._conn(1)),
            (100, M._act(1, T1)),
            (200, M._act(1, T2)),
        ],
        faults=("sa_change_on_active_socket_accepted",),
    )
    assert detail == "ACT_RSP s1 rc=10 | reg 0E01>1"


def test_fault_duplicate_sa_accepted() -> None:
    detail = _probe(
        [
            (0, M._conn(1)),
            (100, M._act(1, T1)),
            (200, M._conn(2)),
            (300, M._act(2, T1)),
        ],
        faults=("duplicate_sa_other_socket_accepted",),
    )
    assert detail == "ACT_RSP s2 rc=10 | reg 0E00>2"


def test_fault_fifth_registration_accepted() -> None:
    detail = _probe(
        [
            (0, M._conn(1)),
            (100, M._act(1, T1)),
            (200, M._conn(2)),
            (300, M._act(2, T2)),
            (400, M._conn(3)),
            (500, M._act(3, T3)),
            (600, M._conn(4)),
            (700, M._act(4, T4)),
            (800, M._conn(5)),
            (900, M._act(5, T5)),
        ],
        faults=("fifth_registration_accepted",),
    )
    assert detail == (
        "ACT_RSP s5 rc=10 | reg 0E00>1,0E01>2,0E02>3,0E03>4,0E04>5"
    )


@pytest.mark.parametrize(
    ("fault", "steps", "expected"),
    [
        (
            "unknown_sa_activation_accepted",
            [(0, M._conn(1)), (100, M._act(1, 0x0F00))],
            "ACT_RSP s1 rc=10 | reg 0F00>1",
        ),
        (
            "positive_ack_missing",
            [
                (0, M._conn(1)),
                (100, M._act(1, T1)),
                (200, M._diag(1, T1, ECU_TARGETS[0])),
            ],
            "FWD 0001:1A | reg 0E00>1",
        ),
    ],
)
def test_fault_switch_reported_in_probe(
    fault: str,
    steps: list[tuple[int, Any]],
    expected: str,
) -> None:
    assert _probe(steps, faults=(fault,)) == expected
    assert _probe(steps) != expected


def test_limitation_accumulates_samples_without_view_change() -> None:
    steps = [
        (0, M._conn(1)),
        (100, M._act(1, T1)),
        (200, M._diag(1, T1, ECU_TARGETS[0])),
    ]
    gw_ok = _gw(steps)
    gw_lim = _gw(steps, faults=(LIMITATION_KEY,))
    assert gw_ok.view() == gw_lim.view()
    assert gw_lim.counters["retransmit_samples"] == (
        MD.RETRANSMIT_SAMPLES_PER_FRAME * 3
    )
    assert gw_ok.counters["retransmit_samples"] == 0


# ── 감독관 · 사유 분류 ───────────────────────────────────────────────────────


def test_classify_unknown_sa_activation() -> None:
    ref = ((), ((SOCK_CONNECTED, 0, 0),), ("ACT_RSP s1 rc=06",))
    flt = ((), ((SOCK_ACTIVATED, 0x0F00, 0),), ("ACT_RSP s1 rc=10",))
    assert (
        classify_mismatch("ACT s=1 sa=0F00 at=00", ref, flt)
        == "unknown_sa_activation_accepted"
    )


def test_classify_unclassified_fallback() -> None:
    empty = ((), (), ())
    assert classify_mismatch("IDLE", empty, ((), (), ("X",))) == (
        UNCLASSIFIED_REASON
    )


def test_monitor_latch_clear_time() -> None:
    mon = RoutingMonitor()
    mon.checkpoint(
        100, "IDLE", ref_view=((), (), ()), flt_view=((), (), ("X",))
    )
    assert mon.latched_cleared_t is None
    assert len(mon.fault_log) == 1
    mon.checkpoint(
        200, "IDLE", ref_view=((), (), ()), flt_view=((), (), ())
    )
    assert mon.latched_cleared_t == 200
    assert mon.latched == {}


def test_monitor_no_event_when_equal() -> None:
    mon = RoutingMonitor()
    mon.checkpoint(
        100, "IDLE", ref_view=((), (), ()), flt_view=((), (), ())
    )
    assert mon.fault_log == []
    assert mon.checkpoints == 1


def test_monitor_active_domains() -> None:
    mon = RoutingMonitor()
    mon._flag(100, "unknown_sa_activation_accepted")
    mon._flag(200, "fifth_registration_accepted")
    assert mon.active_domains() == ("ACTIVATE", "CAP")


def test_format_view_and_probe() -> None:
    gw = _gw([(0, M._conn(1)), (100, M._act(1, T1))])
    assert "ACT_RSP s1 rc=10" in format_view(gw.view())
    assert "reg[0E00>1]" in format_view(gw.view())
    assert format_probe(gw.view()) == "ACT_RSP s1 rc=10 | reg 0E00>1"


# ── 시뮬레이션 — 정상 3갈래 ──────────────────────────────────────────────────


def test_schedule_ops_and_idle_counts(run: dict[str, Any]) -> None:
    usage = run["vectors"]["policy"]["schedule"]
    assert usage["op_steps"] == 82
    assert usage["idle_steps"] == 218
    assert usage["op_steps"] + usage["idle_steps"] == TOTAL_STEPS


def test_normal_suite_summary(run: dict[str, Any]) -> None:
    n = run["normal"]
    assert n["trials"] == 600
    assert n["false_alarms"] == 0
    assert n["false_positive_rate_pct"] == 0.0
    assert n["wilson95_upper_pct"] == 0.6362
    assert n["ops_total"] == 32800
    assert n["checkpoints_total"] == 120000
    assert n["event_count_total"] == 0


@pytest.mark.parametrize(
    ("family", "ops", "checkpoints", "ops_per_trial"),
    [
        ("normal_full_flow", 16400, 60000, 82),
        ("normal_activation_flow", 6400, 20000, 32),
        ("normal_routing_keepalive_flow", 10000, 40000, 50),
    ],
)
def test_normal_family_values(
    run: dict[str, Any],
    family: str,
    ops: int,
    checkpoints: int,
    ops_per_trial: int,
) -> None:
    f = run["normal"]["families"][family]
    assert f["trials"] == 200
    assert f["false_alarms"] == 0
    assert f["ops_total"] == ops
    assert f["checkpoints_total"] == checkpoints
    assert f["ops_per_trial"]["median"] == ops_per_trial
    assert f["event_count_total"] == 0


def test_normal_counters(run: dict[str, Any]) -> None:
    c = run["normal"]["counters_ref_total"]
    assert c["act_ok"] == 6400
    assert c["act_denied"] == 2000
    assert c["diag_ok"] == 1200
    assert c["diag_nack"] == 1200
    assert c["fwd"] == 2000
    assert c["alive_req"] == 2400
    assert c["alive_ok"] == 400
    assert c["alive_bad_sa"] == 400
    assert c["closed_alive_timeout"] == 800
    assert c["closed_bad_sa"] == 400
    assert c["closed_tester"] == 400
    assert c["retransmit_samples"] == 0
    assert c["leak_kept"] == 0


# ── 시뮬레이션 — 시나리오 15종 · 총계 ────────────────────────────────────────


def test_all_target_scenarios_detected(run: dict[str, Any]) -> None:
    for key in TARGET_KEYS:
        s = run["scenarios"][key]
        assert s["detected"] == 200
        assert s["isolated"] == 200
        assert s["recovered"] == 200
        assert s["extra_reasons"] == []
        assert s["blast_radius"] == 1
        assert s["affected_domains"] == s["expected_domains"]
        assert s["control_false_alarms"] == 0
        assert s["out_of_window_false_alarm_trials"] == 0
        assert s["state_converged_end"] == 200


@pytest.mark.parametrize(
    ("key", "first", "last", "recovery", "events"),
    [
        ("unknown_sa_activation_accepted", 800, 1400, 1700, 7),
        ("unsupported_activator_type_accepted", 2800, 3400, 3700, 7),
        ("sa_change_on_active_socket_accepted", 4800, 5400, 5700, 7),
        ("duplicate_sa_other_socket_accepted", 6800, 7400, 7700, 7),
        ("fifth_registration_accepted", 9000, 9400, 9700, 5),
        ("unactivated_socket_diag_forwarded", 10800, 10800, 11100, 1),
        ("source_sa_mismatch_forwarded", 12800, 12800, 13100, 1),
        ("unknown_target_forwarded", 14800, 14800, 15100, 1),
        ("broadcast_not_fanned_out", 16800, 16800, 17100, 1),
        ("positive_ack_missing", 18800, 18800, 19100, 1),
        ("alive_check_not_sent", 21100, 21400, 21700, 4),
        ("alive_check_timeout_ignored", 23400, 23400, 23700, 1),
        ("alive_check_wrong_sa_accepted", 25200, 25400, 25700, 3),
        ("closed_socket_registration_leaked", 26800, 27400, 27700, 7),
    ],
)
def test_scenario_timing_vectors(
    run: dict[str, Any],
    key: str,
    first: int,
    last: int,
    recovery: int,
    events: int,
) -> None:
    s = run["scenarios"][key]
    assert s["first_detection_time_ms"] == first
    assert s["last_event_time_ms"] == last
    assert s["recovery_time_median_ms"] == recovery
    assert s["event_count_total"] // s["trials"] == events


def test_scenario_detection_latencies(run: dict[str, Any]) -> None:
    latencies = {
        key: run["scenarios"][key]["detection_latency_ms"]
        for key in TARGET_KEYS
    }
    assert latencies["unknown_sa_activation_accepted"] == 0
    assert latencies["fifth_registration_accepted"] == 200
    assert latencies["alive_check_not_sent"] == 300
    assert latencies["alive_check_wrong_sa_accepted"] == 400
    assert latencies["alive_check_timeout_ignored"] == 600


def test_limitation_scenario_zero(run: dict[str, Any]) -> None:
    s = run["scenarios"][LIMITATION_KEY]
    assert s["limitation"] is True
    assert s["detected"] == 0
    assert s["event_count_total"] == 0
    assert s["first_detection_time_ms"] is None
    assert s["recovered"] == 200
    assert s["retransmit_samples_flt"] == 1600
    assert s["counters_flt"]["retransmit_samples"] == 1600


def test_totals_summary(run: dict[str, Any]) -> None:
    t = run["totals"]
    assert t["target_scenarios"] == 14
    assert t["target_trials"] == 2800
    assert t["detected"] == 2800
    assert t["detection_rate_pct"] == 100.0
    assert t["wilson95_lower_pct"] == 99.863
    assert t["isolated"] == 2800
    assert t["recovered"] == 2800
    assert t["limitation_trials"] == 200
    assert t["limitation_detected"] == 0
    assert t["limitation_wilson95_upper_pct"] == 1.8845
    assert t["control_trials"] == 3000
    assert t["control_false_alarms"] == 0
    assert t["control_wilson95_upper_pct"] == 0.1279
    assert t["fault_events"] == 10600
    assert t["ops"] == 246000
    assert t["checkpoints"] == 900000
    assert t["retransmit_samples_flt"] == 1600
    assert t["leak_kept_flt"] == 200


def test_totals_counters(run: dict[str, Any]) -> None:
    ref = run["totals"]["counters_ref"]
    flt = run["totals"]["counters_flt"]
    assert ref["act_ok"] == 48000 and flt["act_ok"] == 48800
    assert ref["act_denied"] == 15000 and flt["act_denied"] == 14200
    assert ref["diag_ok"] == 9000 and flt["diag_ok"] == 9600
    assert ref["diag_nack"] == 9000 and flt["diag_nack"] == 8400
    assert ref["fwd"] == 15000 and flt["fwd"] == 15200
    assert ref["alive_req"] == 18000 and flt["alive_req"] == 17800
    assert flt["alive_suppressed"] == 800
    assert flt["alive_timeout_ignored"] == 200
    assert flt["closed_alive_timeout"] == 5600
    assert ref["closed_alive_timeout"] == 6000
    assert flt["leak_kept"] == 200
    assert flt["retransmit_samples"] == 1600


def test_probe_vectors_regenerated(run: dict[str, Any]) -> None:
    probes = run["vectors"]["probe_vectors"]
    assert len(probes) == 40
    by_name = {p["name"]: p["detail"] for p in probes}
    assert by_name["act_success"] == "ACT_RSP s1 rc=10 | reg 0E00>1"
    assert by_name["sa_change_denied"] == "ACT_RSP s1 rc=08 | reg 0E00>1"
    assert by_name["duplicate_sa_denied"] == "ACT_RSP s2 rc=09 | reg 0E00>1"
    assert by_name["diag_broadcast"] == (
        "ACK 00+FWD 0001:1A+FWD 0002:1A+FWD 0003:1A | reg 0E00>1"
    )
    assert by_name["alive_check_sent"] == "ALIVE_REQ s1 | reg 0E00>1"
    assert by_name["alive_check_timeout_closes"] == "CLOSE s1 | reg -"
    assert by_name["fault_close_leaks_registration"] == "- | reg 0E00>1"
    assert by_name["connected_idle_closes"] == "CLOSE s1 | reg -"
    assert M.build_probe_vectors() == probes


def test_trace_summary(run: dict[str, Any]) -> None:
    trace = run["vectors"]["trace"]
    assert trace["scenario"] == M.TRACE_SCENARIO
    assert trace["seed"] == 14536280425132876083
    assert trace["steps"] == 300
    assert trace["event_count"] == 7
    assert trace["first_event_time_ms"] == 4800
    assert trace["last_event_time_ms"] == 5400
    assert trace["recovery_time_ms"] == 5700
    assert trace["recovery_latency_ms"] == 300
    assert trace["state_digest_end"] == "aa933a99b0acd640"
    assert trace["kinds"] == {"fault": 7, "phase": 15, "step": 300}
    assert trace["fault_events"] == {
        "sa_change_on_active_socket_accepted": 7
    }


def test_replay_digest_match(run: dict[str, Any]) -> None:
    rep = run["vectors"]["replay"]
    assert rep["match"] is True
    assert rep["digest_a"] == rep["digest_b"] == "aa933a99b0acd640"
    assert rep["seed"] == 14536280425132876083


def test_distinct_digests_per_scenario(run: dict[str, Any]) -> None:
    for key in SCENARIO_ORDER:
        assert run["scenarios"][key]["distinct_digests"] == 200


def test_same_seed_replay_timeline() -> None:
    spec = SCENARIOS_BY_KEY[M.TRACE_SCENARIO]
    seed = M._trial_seed(BASE_SEED, SCENARIO_ORDER.index(spec.key) + 1, 0)
    a = M._run_timeline(
        seed,
        faults=frozenset({spec.switch}),
        f_start=spec.fault_start_ms,
        f_end=spec.fault_end_ms,
    )
    b = M._run_timeline(
        seed,
        faults=frozenset({spec.switch}),
        f_start=spec.fault_start_ms,
        f_end=spec.fault_end_ms,
    )
    assert a["state_digest_end"] == b["state_digest_end"]
    assert a["event_count"] == 7


def test_run_without_faults_is_clean() -> None:
    raw = M._run_timeline(12345, faults=EMPTY_FAULTS, phases=M.ALL_PHASES)
    assert raw["event_count"] == 0
    assert raw["state_converged_end"] is True
    assert raw["ops"] == 82


# ── 게이트 ───────────────────────────────────────────────────────────────────


def test_gate_all_checks_pass(checks: list[dict[str, Any]]) -> None:
    failed = [c for c in checks if not c["ok"]]
    assert failed == []


def test_gate_check_counts(checks: list[dict[str, Any]]) -> None:
    summary = G._group_summary(checks)
    assert summary["model"]["total"] == 158
    assert summary["normal"]["total"] == 37
    assert summary["scenario"]["total"] == 277
    assert summary["contract"]["total"] == 1742
    assert summary["replay"]["total"] == 17
    assert len(checks) == 2231
    assert all(row["passed"] == row["total"] for row in summary.values())


def test_gate_fails_on_tampered_normal(run: dict[str, Any]) -> None:
    tampered = copy.deepcopy(run)
    tampered["normal"]["false_alarms"] = 1
    result = G.evaluate(tampered)
    assert any(
        not c["ok"] and c["group"] == "normal" for c in result
    )


def test_gate_fails_on_tampered_scenario(run: dict[str, Any]) -> None:
    tampered = copy.deepcopy(run)
    key = TARGET_KEYS[0]
    tampered["scenarios"][key]["detected"] = 199
    result = G.evaluate(tampered)
    assert any(
        not c["ok"] and c["group"] == "scenario" for c in result
    )
    assert any(
        not c["ok"] and c["group"] == "contract" for c in result
    )


def test_gate_fails_on_tampered_probe(run: dict[str, Any]) -> None:
    tampered = copy.deepcopy(run)
    tampered["vectors"]["probe_vectors"][1]["detail"] = "X"
    result = G.evaluate(tampered)
    assert any(not c["ok"] and c["group"] == "model" for c in result)


def test_gate_fails_on_tampered_seed(run: dict[str, Any]) -> None:
    tampered = copy.deepcopy(run)
    tampered["vectors"]["seeds"]["seed_for_0"] = "0000000000000000"
    result = G.evaluate(tampered)
    assert any(not c["ok"] for c in result)


def test_gate_fails_on_tampered_totals(run: dict[str, Any]) -> None:
    tampered = copy.deepcopy(run)
    tampered["totals"]["fault_events"] = 0
    result = G.evaluate(tampered)
    assert any(
        not c["ok"] and c["group"] == "contract" for c in result
    )


def test_gate_leaf_checks_collects_leaf() -> None:
    collected: list[dict[str, Any]] = []
    G._leaf_checks(
        collected, "contract", "x", {"a": 1, "b": [1, 2]}, {"a": 1, "b": [1, 2]}
    )
    assert all(c["ok"] for c in collected)
    assert len(collected) == 3


def test_gate_render_text_contains_verdict(run: dict[str, Any]) -> None:
    checks = G.evaluate(run)
    gate = {
        "scenario_order": run["scenario_order"],
        "scenarios": run["scenarios"],
        "normal": run["normal"],
        "totals": run["totals"],
        "checks": checks,
        "summary": {
            "passed": len(checks),
            "total": len(checks),
            "failed": 0,
            "verdict": "PASS",
            "groups": G._group_summary(checks),
        },
    }
    text = G.render_text(gate)
    assert "PASS (2231/2231)" in text
    assert "| tcp_retransmit_timer_unobservable | 0/200 |" in text
