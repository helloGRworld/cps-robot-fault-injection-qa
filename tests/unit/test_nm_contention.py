"""차량 SW QA #30 — 다중 노드 CAN NM 경합·NM PDU 페이로드 비트 검증 단위 테스트.

모델(NM 상태 5종 · 타이머 500/600/1,500/500 ms · NM PDU 8바이트(소스 ID · 제어 비트
벡터 · 길이) · 슬롯 0→3 중재 · 중재 패배 재시도 · TEC·REC +8 × 4 · ERROR_PASSIVE
127 · 성공 송신 TEC -1 · 성공 수신 REC -1 · 결함 스위치 17종 · 감독관 epoch 분류),
시뮬레이션(17구간 612스텝 · 정상 3갈래 · 시나리오 16종 + 한계 1종 · 대조),
게이트(2,333검사)를 확인한다.
"""

from __future__ import annotations

import copy
from typing import Any

import pytest

from experiments.vehicle_sw.nm_contention import gate_nm30 as G
from experiments.vehicle_sw.nm_contention import nm_contention_model as MD
from experiments.vehicle_sw.nm_contention import nm_contention_sim as M
from experiments.vehicle_sw.nm_contention.nm_contention_model import (
    ANOMALY_LATCH_MS,
    BASE_SEED,
    CBV_AWB,
    CBV_PNI,
    CBV_RMR,
    DEFAULT_TRIALS,
    DOMAIN_ORDER,
    EMPTY_FAULTS,
    ERR_COUNTER_STEP,
    ERR_STATES,
    FAULT_DOMAINS,
    FAULT_SWITCHES,
    LIMITATION_KEY,
    NM_AWAKE,
    NM_MSG_CYCLE_MS,
    NM_REPEAT_MS,
    NM_STATES,
    NM_TIMEOUT_MS,
    NM_WAIT_BUS_SLEEP_MS,
    NODE_ADDR_POOL,
    NUM_NODES,
    OP_IDLE,
    OP_KINDS,
    PDU_LEN,
    PEER_ADDR_POOL,
    PHASE_STEPS,
    REC_PASSIVE_TH,
    RX_ERR_BURST_COUNT,
    SCENARIO_ORDER,
    STEP_MS,
    TEC_PASSIVE_TH,
    TOTAL_MS,
    TOTAL_STEPS,
    WINDOW_END_STEP,
    WINDOW_START_STEP,
    Bus,
    NmMonitor,
    classify_epoch,
    nm_id_for,
    pick_identity,
    seed_for,
    wilson_interval_pct,
)

TARGET_KEYS = [s.key for s in M.SCENARIOS if not s.limitation]
LIMITATION_KEYS = [s.key for s in M.SCENARIOS if s.limitation]
Op = tuple[str, int, int]


def _bus(
    steps: list[tuple[int, Op]],
    faults: tuple[str, ...] = (),
    until: int | None = None,
) -> Bus:
    bus = Bus(M.PROBE_IDENTITY)
    bus.faults = frozenset(faults)
    by_step = dict(steps)
    last = max((s for s, _ in steps), default=0)
    end = until if until is not None else last
    for k in range(end + 1):
        bus.step(by_step.get(k, M._IDLE), k)
    return bus


def _probe(
    steps: list[tuple[int, Op]],
    faults: tuple[str, ...] = (),
    until: int | None = None,
) -> tuple[str, str]:
    return M._probe_run(steps, faults=faults, until=until)


def _monitor_run(
    steps: list[tuple[int, Op]],
    faults: tuple[str, ...],
    until: int,
) -> NmMonitor:
    ref = Bus(M.PROBE_IDENTITY)
    flt = Bus(M.PROBE_IDENTITY)
    flt.faults = frozenset(faults)
    mon = NmMonitor()
    by_step = dict(steps)
    last_ctx = OP_IDLE
    for k in range(until + 1):
        op = by_step.get(k, M._IDLE)
        if op[0] != OP_IDLE:
            last_ctx = M._ctx_of(op)
        ref.step(op, k)
        flt.step(op, k)
        mon.checkpoint(
            k * STEP_MS,
            last_ctx,
            ref_view=ref.view(),
            flt_view=flt.view(),
        )
    mon.finalize(until * STEP_MS)
    return mon


WAKE_STEPS: list[tuple[int, Op]] = [(1, M._net_on(0x1))]
WAKE_RELEASE_STEPS: list[tuple[int, Op]] = [
    (1, M._net_on(0x1)),
    (2, M._net_off(0x1)),
]
ALL_WAKE_STEPS: list[tuple[int, Op]] = [(1, M._net_on(0xF))]
RX_ERR_STEPS: list[tuple[int, Op]] = M._rx_err_steps(5)
BURST_WAKE_STEPS: list[tuple[int, Op]] = M._burst_then_wake_steps()


@pytest.fixture(scope="module")
def run() -> dict[str, Any]:
    return M.run_experiment()


@pytest.fixture(scope="module")
def checks(run: dict[str, Any]) -> list[dict[str, Any]]:
    return G.evaluate(run)


# ── 결정론 PRNG · 시드 · 식별자 · Wilson ─────────────────────────────────────


def test_splitmix_known_vector() -> None:
    assert MD.SplitMix64(0).next_u64() == 0xE220A8397B1DCDAF
    assert MD.SplitMix64(1).next_u64() == 0x910A2DEC89025CC1


def test_seed_for_vectors() -> None:
    assert f"{seed_for(BASE_SEED, 0):016X}" == "A44884835889FA95"
    assert f"{seed_for(BASE_SEED, 1):016X}" == "BF895707D089E4C1"


def test_seed_for_distinct() -> None:
    values = {seed_for(BASE_SEED, salt) for salt in range(200)}
    assert len(values) == 200


def test_pick_identity_shape() -> None:
    ident = pick_identity(1234)
    assert ident.node_addr in NODE_ADDR_POOL
    assert len(ident.peer_addrs) == 3
    assert len(set(ident.peer_addrs)) == 3
    assert all(a in PEER_ADDR_POOL for a in ident.peer_addrs)
    assert 0 <= ident.vin_tag <= 0xFFFF
    assert set(ident.as_dict()) == {"node_addr", "peer_addrs", "vin_tag"}
    assert len(ident.addresses()) == NUM_NODES
    assert len(set(ident.addresses())) == NUM_NODES


def test_pick_identity_vectors() -> None:
    assert pick_identity(BASE_SEED).as_dict() == {
        "node_addr": "2A",
        "peer_addrs": "22,25,23",
        "vin_tag": "B391",
    }
    trace_seed = 4132809988524511788
    assert pick_identity(trace_seed).as_dict() == {
        "node_addr": "24",
        "peer_addrs": "25,26,22",
        "vin_tag": "C85E",
    }


def test_nm_id_slot_priority() -> None:
    ident = pick_identity(BASE_SEED)
    addrs = ident.addresses()
    ids = [nm_id_for(slot, addrs[slot]) for slot in range(NUM_NODES)]
    assert ids == sorted(ids)
    assert len(set(ids)) == NUM_NODES
    assert all(0x400 <= i <= 0x4FF for i in ids)


@pytest.mark.parametrize(
    ("successes", "total", "expected"),
    [
        (0, 600, (0.0, 0.6362)),
        (0, 200, (0.0, 1.8845)),
        (200, 200, (98.1155, 100.0)),
        (0, 3200, (0.0, 0.1199)),
        (3200, 3200, (99.8801, 100.0)),
        (0, 3400, (0.0, 0.1129)),
        (0, 4200, (0.0, 0.0914)),
    ],
)
def test_wilson_interval(
    successes: int, total: int, expected: tuple[float, float]
) -> None:
    assert wilson_interval_pct(successes, total) == expected


def test_wilson_zero_total() -> None:
    assert wilson_interval_pct(0, 0) == (0.0, 100.0)


# ── 상수 · 제목 · 순서 ──────────────────────────────────────────────────────


def test_module_constants() -> None:
    assert MD.MODULE_NUMBER == 30
    assert MD.EXPERIMENT == "vehicle_sw/nm_contention"
    assert MD.BASE_SEED == BASE_SEED == 20261253
    assert MD.DEFAULT_TRIALS == DEFAULT_TRIALS == 200
    assert STEP_MS == 100
    assert PHASE_STEPS == 36
    assert MD.NUM_PHASES == 17
    assert TOTAL_STEPS == 612
    assert TOTAL_MS == 61200
    assert (WINDOW_START_STEP, WINDOW_END_STEP) == (7, 29)
    assert ANOMALY_LATCH_MS == 300
    assert NUM_NODES == 4


def test_timer_constants() -> None:
    assert (NM_MSG_CYCLE_MS, NM_REPEAT_MS) == (500, 600)
    assert (NM_TIMEOUT_MS, NM_WAIT_BUS_SLEEP_MS) == (1500, 500)
    assert MD.NM_MSG_CYCLE_STEPS == 5
    assert MD.NM_REPEAT_STEPS == 6
    assert MD.NM_TIMEOUT_STEPS == 15
    assert MD.NM_WAIT_BUS_SLEEP_STEPS == 5


def test_counter_and_pdu_constants() -> None:
    assert (ERR_COUNTER_STEP, RX_ERR_BURST_COUNT) == (8, 4)
    assert (TEC_PASSIVE_TH, REC_PASSIVE_TH) == (127, 127)
    assert MD.TX_SUCCESS_TEC_DEC == 1
    assert MD.RX_SUCCESS_REC_DEC == 1
    assert PDU_LEN == 8
    assert (CBV_RMR, CBV_AWB, CBV_PNI) == (1, 2, 4)
    assert MD.CBV_RESERVED_MASK == 0xF8
    assert MD.RESERVED_LEAK_BIT == 0x08
    assert MD.WRONG_SRC_OFFSET == 0x40


def test_states() -> None:
    assert NM_STATES == ("BS", "PBS", "RM", "NO", "RS")
    assert NM_AWAKE == ("RM", "NO", "RS")
    assert ERR_STATES == ("ACTIVE", "PASSIVE")


def test_title_shape() -> None:
    assert MD.TITLE.startswith("차량 SW QA #30: ")
    assert 35 <= len(MD.TITLE) <= 45
    assert "[" not in MD.TITLE and "]" not in MD.TITLE
    for banned in ("TEO", "피클", "블루밍", "비서실", "면접", "포트폴리오"):
        assert banned not in MD.TITLE


def test_scenario_order_shape() -> None:
    assert len(SCENARIO_ORDER) == 17
    assert len(set(SCENARIO_ORDER)) == 17
    assert SCENARIO_ORDER[0] == "arb_lost_not_retried"
    assert SCENARIO_ORDER[-1] == LIMITATION_KEY
    assert LIMITATION_KEYS == [LIMITATION_KEY]


def test_domain_order_covers_fault_domains() -> None:
    assert DOMAIN_ORDER == ("CONTEND", "WAKE", "PAYLOAD", "RXERR")
    assert set(FAULT_DOMAINS.values()) == set(DOMAIN_ORDER)
    assert len(FAULT_DOMAINS) == 16
    assert set(FAULT_SWITCHES) == set(SCENARIO_ORDER)
    assert LIMITATION_KEY not in FAULT_DOMAINS
    counts = {d: sum(1 for v in FAULT_DOMAINS.values() if v == d) for d in DOMAIN_ORDER}
    assert counts == {"CONTEND": 4, "WAKE": 3, "PAYLOAD": 5, "RXERR": 4}


def test_op_kinds() -> None:
    assert set(OP_KINDS) == {
        "RESET",
        "NET_REQ_ON",
        "NET_REQ_OFF",
        "RX_ERR",
        "IDLE",
    }
    assert len(OP_KINDS) == 5


# ── 타임라인 ─────────────────────────────────────────────────────────────────


def test_timeline_shape() -> None:
    assert len(M.STEPS) == TOTAL_STEPS == 612
    assert M.STEPS[0].index == 0
    assert M.STEPS[-1].index == 611
    assert M.STEPS[-1].t_ms == TOTAL_MS - STEP_MS == 61100


def test_timeline_phase_boundaries() -> None:
    for phase_index, key in enumerate(SCENARIO_ORDER):
        base = phase_index * PHASE_STEPS
        chunk = M.STEPS[base : base + PHASE_STEPS]
        assert len(chunk) == PHASE_STEPS
        assert {s.phase for s in chunk} == {key}
        assert chunk[0].op[0] == "RESET"
        assert chunk[WINDOW_END_STEP].op[0] == "RESET"
        assert chunk[0].t_ms == phase_index * PHASE_STEPS * STEP_MS


def test_timeline_offsets_contiguous() -> None:
    for phase_index in range(len(SCENARIO_ORDER)):
        chunk = M.STEPS[phase_index * PHASE_STEPS : (phase_index + 1) * PHASE_STEPS]
        assert [s.offset for s in chunk] == list(range(PHASE_STEPS))


def test_scenario_windows() -> None:
    for spec in M.SCENARIOS:
        base = M.PHASE_BASE_MS[spec.key]
        assert spec.fault_start_ms == base + WINDOW_START_STEP * STEP_MS
        assert spec.fault_end_ms == base + WINDOW_END_STEP * STEP_MS
        assert spec.fault_start_ms == base + 700
        assert spec.fault_end_ms == base + 2900


def test_limitation_has_no_domain() -> None:
    spec = M.SCENARIO_BY_KEY[LIMITATION_KEY]
    assert spec.limitation is True
    assert spec.domain == "—"
    for spec in M.SCENARIOS:
        if spec.key != LIMITATION_KEY:
            assert spec.limitation is False
            assert spec.domain == FAULT_DOMAINS[spec.key]


def test_phase_scripts_shape() -> None:
    for key in SCENARIO_ORDER:
        script = M.PHASE_SCRIPTS[key]
        assert len(script) == PHASE_STEPS
        assert script[0][0] == "RESET"
        assert script[WINDOW_END_STEP][0] == "RESET"
        in_window = [op for op in script[WINDOW_START_STEP:WINDOW_END_STEP]]
        assert sum(1 for op in in_window if op[0] != OP_IDLE) >= 1
        assert 3 <= sum(1 for op in script if op[0] != OP_IDLE) <= 8


def test_schedule_op_steps(run: dict[str, Any]) -> None:
    assert run["vectors"]["policy"]["schedule"] == {
        "op_steps": 72,
        "idle_steps": 540,
    }
    assert run["totals"]["ops"] == 244800


# ── 모델 — 정상 흐름 ─────────────────────────────────────────────────────────


def test_wake_local_first_tx() -> None:
    obs, st = _probe(WAKE_STEPS, until=1)
    assert obs == (
        "@1 WAKE 2A local ; @1 TX 2A cbv=03 len=8 ; @1 WAKE 22 passive ; "
        "@1 WAKE 25 passive ; @1 WAKE 23 passive"
    )
    assert st == (
        "A:RM/ACTIVE/tec=0/rec=0/req=1 B:RM/ACTIVE/tec=0/rec=0/req=0 "
        "C:RM/ACTIVE/tec=0/rec=0/req=0 D:RM/ACTIVE/tec=0/rec=0/req=0"
    )


def test_wake_local_three_way_contention() -> None:
    obs, _st = _probe(WAKE_STEPS, until=4)
    assert "@2 TX 22 cbv=01 len=8 ; @2 ARB_LOST 25 ; @2 ARB_LOST 23" in obs
    assert "@3 TX 25 cbv=01 len=8 ; @3 ARB_LOST 23" in obs
    assert "@4 TX 23 cbv=01 len=8" in obs


def test_all_wake_four_way_contention() -> None:
    obs, _st = _probe(ALL_WAKE_STEPS, until=4)
    assert "@1 TX 2A cbv=03 len=8 ; @1 ARB_LOST 22 ; @1 ARB_LOST 25 ; " in obs
    assert "@1 ARB_LOST 23" in obs
    assert "@2 TX 22 cbv=03 len=8 ; @2 ARB_LOST 25 ; @2 ARB_LOST 23" in obs
    assert "@4 TX 23 cbv=03 len=8" in obs
    assert obs.count("cbv=03") == 4


def test_wake_release_to_ready_sleep() -> None:
    obs, st = _probe(WAKE_RELEASE_STEPS, until=7)
    assert "@6 TX 2A cbv=01 len=8" in obs
    assert "@7 REPEAT_EXIT 2A to=RS" in obs
    assert "@7 TX 22 cbv=00 len=8" in obs
    assert st.startswith("A:RS/ACTIVE/tec=0/rec=0/req=0")


def test_periodic_frames_keep_nm_timeout_refreshed() -> None:
    # 깨어 있는 노드들이 500 ms 주기로 서로의 타임아웃을 갱신하므로 타임아웃·슬립은 없다
    bus = _bus(WAKE_RELEASE_STEPS, until=29)
    for node in bus.nodes:
        assert node.nm == "RS"
    assert bus.counters["timeouts"] == 0
    assert bus.counters["sleep_enters"] == 0
    assert bus.counters["releases"] == 0


def test_rx_err_to_passive() -> None:
    obs, st = _probe(RX_ERR_STEPS, until=5)
    assert obs == (
        "@0 ERR rx 2A rec=32 tec=0 ; @1 ERR rx 2A rec=64 tec=0 ; "
        "@2 ERR rx 2A rec=96 tec=0 ; @3 ERR rx 2A rec=128 tec=0 ; "
        "@3 ERR_PASSIVE 2A tec=0 rec=128 ; @4 ERR rx 2A rec=160 tec=0"
    )
    assert "A:BS/PASSIVE/tec=0/rec=160/req=0" in st


def test_rx_err_decays_on_successful_rx() -> None:
    obs, st = _probe(BURST_WAKE_STEPS, until=10)
    assert obs.endswith("@10 TX 2A cbv=01 len=8")
    assert "A:RM/PASSIVE/tec=0/rec=157/req=1" in st


def test_tx_success_decrements_tec() -> None:
    bus = Bus(M.PROBE_IDENTITY)
    bus.nodes[0].tec = 5
    bus.nodes[0].nm = "RM"
    bus.nodes[0].cycle_deadline = 0
    bus.step(M._IDLE, 0)
    assert bus.nodes[0].tec == 4
    assert bus.counters["nm_tx"] == 1


def test_no_fault_counters_baseline() -> None:
    bus = _bus(ALL_WAKE_STEPS, until=29)
    c = bus.counters
    assert c["local_wakes"] == 4
    assert c["passive_wakes"] == 0
    assert c["arb_lost"] == 6
    assert c["nm_tx"] == 24
    assert c["nm_tx_rmr"] == 5
    assert c["nm_tx_awb"] == 4
    assert c["nm_rx"] == 72
    assert c["repeat_exits"] == 4
    assert c["bus_load_samples"] == 0
    assert c["rm_reenters"] == 0
    assert c["err_passive_enters"] == 0


# ── 모델 — 결함 16종 ─────────────────────────────────────────────────────────


def test_fault_arb_lost_not_retried() -> None:
    ref_obs, _ = _probe(ALL_WAKE_STEPS, until=6)
    obs, _ = _probe(ALL_WAKE_STEPS, ("arb_lost_not_retried",), until=6)
    assert "@2 TX 22 cbv=03 len=8" in ref_obs
    assert "@3 TX 25 cbv=03 len=8" in ref_obs
    assert "@2 TX" not in obs
    assert "@3 TX" not in obs
    # 패배 노드는 재시도 대신 다음 주기(6스텝)에야 다시 송신한다
    assert "@6 TX 2A cbv=01 len=8 ; @6 ARB_LOST 22 ; @6 ARB_LOST 25 ; " in obs
    assert "@6 ARB_LOST 23" in obs


def test_fault_arb_winner_highest_id() -> None:
    obs, _ = _probe(ALL_WAKE_STEPS, ("arb_winner_highest_id",), until=4)
    assert "@1 TX 23 cbv=03 len=8 ; @1 ARB_LOST 2A ; @1 ARB_LOST 22 ; " in obs
    assert "@1 ARB_LOST 25" in obs
    assert "@4 TX 2A cbv=03 len=8" in obs


def test_fault_arb_lost_counts_tec() -> None:
    bus = _bus(ALL_WAKE_STEPS, ("arb_lost_counts_tec",), until=1)
    # 4-way 경합 1스텝: 패배 노드 3개가 각각 TEC +8
    assert [n.tec for n in bus.nodes] == [0, 8, 8, 8]
    # 이기면 TEC -1, 지면 +8 이 반복된다(아직 PASSIVE 아님)
    bus4 = _bus(ALL_WAKE_STEPS, ("arb_lost_counts_tec",), until=4)
    assert [n.tec for n in bus4.nodes] == [0, 7, 15, 23]
    assert all(n.err == "ACTIVE" for n in bus4.nodes)


def test_fault_arb_collision_allowed() -> None:
    obs, _ = _probe(ALL_WAKE_STEPS, ("arb_collision_allowed",), until=1)
    assert obs.count("COLLISION") == 3
    assert "@1 TX 22 cbv=03 len=8 COLLISION" in obs


def test_fault_awb_missing() -> None:
    obs, _ = _probe(WAKE_STEPS, ("awb_missing",), until=1)
    assert "@1 TX 2A cbv=01 len=8" in obs


def test_fault_awb_sticky() -> None:
    obs, _ = _probe(WAKE_STEPS, ("awb_sticky",), until=12)
    assert "@1 TX 2A cbv=03 len=8" in obs
    assert "@6 TX 2A cbv=03 len=8" in obs
    assert "@11 TX 2A cbv=02 len=8" in obs


def test_fault_passive_wake_sets_awb() -> None:
    obs, _ = _probe(WAKE_STEPS, ("passive_wake_sets_awb",), until=4)
    assert "@2 TX 22 cbv=03 len=8" in obs
    assert "@1 TX 2A cbv=03 len=8" in obs


def test_fault_rmr_bit_missing() -> None:
    obs, _ = _probe(WAKE_STEPS, ("rmr_bit_missing",), until=6)
    assert "@1 TX 2A cbv=02 len=8" in obs
    assert "@2 TX 22 cbv=00 len=8" in obs


def test_fault_rmr_bit_stuck_rs() -> None:
    obs, st = _probe(WAKE_RELEASE_STEPS, ("rmr_bit_stuck_rs",), until=7)
    assert "@7 TX 22 cbv=01 len=8" in obs
    assert "@7 RM_REENTER 2A" in obs
    assert "B:RS" in st and "A:RM" in st


def test_fault_src_id_wrong() -> None:
    obs, _ = _probe(WAKE_STEPS, ("src_id_wrong",), until=4)
    assert "@1 TX 6A cbv=03 len=8" in obs
    assert "@2 TX 62 cbv=01 len=8" in obs


def test_fault_reserved_bits_nonzero() -> None:
    obs, _ = _probe(WAKE_STEPS, ("reserved_bits_nonzero",), until=1)
    assert "@1 TX 2A cbv=0B len=8" in obs


def test_fault_payload_len_short() -> None:
    obs, _ = _probe(WAKE_STEPS, ("payload_len_short",), until=1)
    assert "@1 TX 2A cbv=03 len=6" in obs


def test_fault_rx_error_not_counted() -> None:
    obs, st = _probe(RX_ERR_STEPS, ("rx_error_not_counted",), until=4)
    assert "@4 ERR rx 2A rec=0 tec=0" in obs
    assert "A:BS/ACTIVE/tec=0/rec=0/req=0" in st


def test_fault_rx_error_counts_tec() -> None:
    obs, st = _probe(RX_ERR_STEPS, ("rx_error_counts_tec",), until=4)
    assert "@3 ERR_PASSIVE 2A tec=128 rec=0" in obs
    assert "@4 ERR rx 2A rec=0 tec=160" in obs
    assert "A:BS/PASSIVE/tec=160/rec=0/req=0" in st


def test_fault_rec_passive_not_entered() -> None:
    obs, st = _probe(RX_ERR_STEPS, ("rec_passive_not_entered",), until=4)
    assert "ERR_PASSIVE" not in obs
    assert "A:BS/ACTIVE/tec=0/rec=160/req=0" in st


def test_fault_rec_not_decrementing() -> None:
    obs, st = _probe(BURST_WAKE_STEPS, ("rec_not_decrementing",), until=10)
    assert "A:RM/PASSIVE/tec=0/rec=160/req=1" in st
    assert "@6 TX 22 cbv=01 len=8" in obs


def test_limit_counter_without_output_change() -> None:
    ref_obs, ref_st = _probe(ALL_WAKE_STEPS, until=8)
    flt_obs, flt_st = _probe(ALL_WAKE_STEPS, (LIMITATION_KEY,), until=8)
    assert ref_obs == flt_obs
    assert ref_st == flt_st
    bus_ref = _bus(ALL_WAKE_STEPS, until=8)
    bus_flt = _bus(ALL_WAKE_STEPS, (LIMITATION_KEY,), until=8)
    assert bus_ref.counters["bus_load_samples"] == 0
    assert bus_flt.counters["bus_load_samples"] == 13


# ── 감독관 · 사유 분류 ───────────────────────────────────────────────────────

SCENARIO_FAULTS: list[tuple[str, int, int, int]] = [
    ("arb_lost_not_retried", 800, 18, 100),
    ("arb_winner_highest_id", 4300, 18, 0),
    ("arb_lost_counts_tec", 7900, 22, 0),
    ("arb_collision_allowed", 11500, 19, 0),
    ("awb_missing", 15100, 1, 0),
    ("awb_sticky", 19200, 4, 500),
    ("passive_wake_sets_awb", 22400, 3, 100),
    ("rmr_bit_missing", 25900, 5, 0),
    ("rmr_bit_stuck_rs", 30100, 16, 600),
    ("src_id_wrong", 33100, 18, 0),
    ("reserved_bits_nonzero", 36700, 18, 0),
    ("payload_len_short", 40300, 18, 0),
    ("rx_error_not_counted", 43900, 22, 0),
    ("rx_error_counts_tec", 47500, 22, 0),
    ("rec_passive_not_entered", 51400, 19, 300),
    ("rec_not_decrementing", 55300, 16, 600),
]


@pytest.mark.parametrize(("fault", "first", "events", "latency"), SCENARIO_FAULTS)
def test_classify_each_scenario_fault(
    fault: str, first: int, events: int, latency: int
) -> None:
    spec = M.SCENARIO_BY_KEY[fault]
    idx = SCENARIO_ORDER.index(fault) + 1
    seed = M._trial_seed(BASE_SEED, idx, 0)
    raw = M._run_timeline(
        seed,
        faults=frozenset({fault}),
        f_start=spec.fault_start_ms,
        f_end=spec.fault_end_ms,
    )
    assert raw["seen_reasons"] == [fault]
    assert raw["fault_counts"] == {fault: events}
    assert raw["first_event_time_ms"] == first
    assert raw["first_event_time_ms"] - spec.fault_start_ms == latency
    assert raw["epoch_count"] >= 1
    assert raw["state_converged_end"] is True


def test_classify_no_fault_no_epoch() -> None:
    raw = M._run_timeline(M._trial_seed(BASE_SEED, 1, 0), faults=EMPTY_FAULTS)
    assert raw["fault_counts"] == {}
    assert raw["epoch_count"] == 0
    assert raw["first_event_time_ms"] is None


def test_classify_limit_no_epoch() -> None:
    spec = M.SCENARIO_BY_KEY[LIMITATION_KEY]
    idx = SCENARIO_ORDER.index(LIMITATION_KEY) + 1
    seed = M._trial_seed(BASE_SEED, idx, 0)
    raw = M._run_timeline(
        seed,
        faults=frozenset({LIMITATION_KEY}),
        f_start=spec.fault_start_ms,
        f_end=spec.fault_end_ms,
    )
    assert raw["event_count"] == 0
    assert raw["epoch_count"] == 0
    assert raw["counters_ref"]["bus_load_samples"] == 0
    assert raw["counters_flt"]["bus_load_samples"] == 24


def test_classify_awb_sticky_vs_passive_wake() -> None:
    mon_sticky = _monitor_run(WAKE_STEPS, ("awb_sticky",), 12)
    assert mon_sticky.fault_counts == {"awb_sticky": 2}
    assert mon_sticky.fault_times == {"awb_sticky": 600}
    assert mon_sticky.closed_times == [700, 1200]
    mon_passive = _monitor_run(WAKE_STEPS, ("passive_wake_sets_awb",), 4)
    assert mon_passive.fault_counts == {"passive_wake_sets_awb": 3}
    assert mon_passive.fault_times == {"passive_wake_sets_awb": 200}


def test_classify_only_when_epoch_closes() -> None:
    mon = _monitor_run(WAKE_STEPS, ("awb_missing",), 3)
    assert mon.fault_counts == {"awb_missing": 1}
    assert mon.fault_times == {"awb_missing": 100}
    assert mon.closed_times == [200]
    assert mon.first_mismatch_t == 100
    assert mon.last_mismatch_t == 100
    assert mon.epoch_count == 1


def test_classify_unknown_fallback() -> None:
    state = (
        ("BS", "ACTIVE", 0, 0, 0),
        ("BS", "ACTIVE", 0, 0, 0),
        ("BS", "ACTIVE", 0, 0, 0),
        ("BS", "ACTIVE", 0, 0, 0),
    )
    rows: list[MD.EpochRow] = [(100, ("X",), ("Y",), state, state)]
    assert classify_epoch("IDLE", rows) == "unclassified_mismatch"


def test_classify_empty_rows() -> None:
    assert classify_epoch("IDLE", []) is None


def test_monitor_active_domains() -> None:
    mon = _monitor_run(RX_ERR_STEPS, ("rx_error_not_counted",), 10)
    assert mon.active_domains() == ("RXERR",)
    assert mon.fault_counts == {"rx_error_not_counted": 11}
    assert mon.first_mismatch_t == 0
    assert mon.epoch_count == 1


def test_monitor_no_event_when_equal() -> None:
    mon = NmMonitor()
    view = _bus(WAKE_STEPS, until=2).view()
    assert mon.checkpoint(100, "IDLE", ref_view=view, flt_view=view) == []
    assert mon.fault_log == []
    assert mon.checkpoints == 1


def test_format_view_and_probe() -> None:
    bus = _bus(WAKE_STEPS, until=1)
    assert MD.format_probe(bus.view()) == (
        "WAKE 2A local + TX 2A cbv=03 len=8 + WAKE 22 passive + "
        "WAKE 25 passive + WAKE 23 passive"
    )
    assert "A:RM/ACTIVE/tec=0/rec=0/req=1" in MD.format_view(bus.view())
    empty = Bus(M.PROBE_IDENTITY)
    assert MD.format_probe(empty.view()) == "-"
    assert MD.describe_op(M._net_on(0xF)) == "NET_REQ_ON mask=0F"
    assert MD.describe_op(M._net_off(0x1)) == "NET_REQ_OFF mask=01"
    assert MD.describe_op(M._rx_err(0x1)) == "RX_ERR mask=01"
    assert MD.describe_op(M._RESET) == "RESET"


# ── 실험 요약 ────────────────────────────────────────────────────────────────


def test_normal_suite_summary(run: dict[str, Any]) -> None:
    normal = run["normal"]
    assert normal["trials"] == 600
    assert normal["false_alarms"] == 0
    assert normal["false_positive_rate_pct"] == 0.0
    assert normal["wilson95_upper_pct"] == 0.6362
    assert normal["ops_total"] == 28800
    assert normal["checkpoints_total"] == 244800
    assert normal["event_count_total"] == 0
    assert sorted(normal["families"]) == sorted(M.NORMAL_FAMILIES)


@pytest.mark.parametrize(
    ("family", "ops", "ck", "med", "phases"),
    [
        ("normal_full_flow", 14400, 122400, 72, 17),
        ("normal_contend_wake", 4200, 50400, 21, 7),
        ("normal_payload_rxerr", 10200, 72000, 51, 10),
    ],
)
def test_normal_family_values(
    run: dict[str, Any], family: str, ops: int, ck: int, med: int, phases: int
) -> None:
    row = run["normal"]["families"][family]
    assert row["trials"] == 200
    assert row["false_alarms"] == 0
    assert row["ops_total"] == ops
    assert row["checkpoints_total"] == ck
    ops_pt = row["ops_per_trial"]
    assert ops_pt == {"min": float(med), "median": float(med), "max": float(med)}
    assert len(row["phases"]) == phases


def test_normal_phases_partition() -> None:
    full = set(M.NORMAL_PHASES["normal_full_flow"])
    part = set(M.NORMAL_PHASES["normal_contend_wake"]) | set(
        M.NORMAL_PHASES["normal_payload_rxerr"]
    )
    assert full == part
    assert not set(M.NORMAL_PHASES["normal_contend_wake"]) & set(
        M.NORMAL_PHASES["normal_payload_rxerr"]
    )


def test_normal_counters(run: dict[str, Any]) -> None:
    c = run["normal"]["counters_ref_total"]
    assert c["resets"] == 13600
    assert c["local_wakes"] == 12800
    assert c["passive_wakes"] == 14400
    assert c["arb_lost"] == 26400
    assert c["nm_tx"] == 116000
    assert c["nm_tx_awb"] == 12800
    assert c["nm_tx_rmr"] == 34000
    assert c["nm_rx"] == 348000
    assert c["err_rx_bursts"] == 8000
    assert c["rx_errors"] == 32000
    assert c["err_passive_enters"] == 1600
    assert c["bus_load_samples"] == 0


def test_all_target_scenarios_detected(run: dict[str, Any]) -> None:
    for key in TARGET_KEYS:
        s = run["scenarios"][key]
        assert s["trials"] == 200
        assert s["detected"] == 200
        assert s["isolated"] == 200
        assert s["recovered"] == 200
        assert s["extra_reasons"] == []
        assert s["control_false_alarms"] == 0
        assert s["out_of_window_false_alarm_trials"] == 0
        assert s["state_converged_end"] == 200
        assert s["distinct_digests"] == 200
        assert s["blast_radius"] == 1
        assert set(s["fault_counts_total"]) == {key}
        assert s["ops"] == 14400
        assert s["checkpoints_total"] == 122400


@pytest.mark.parametrize(("fault", "first", "events", "latency"), SCENARIO_FAULTS)
def test_scenario_timing_vectors(
    run: dict[str, Any], fault: str, first: int, events: int, latency: int
) -> None:
    s = run["scenarios"][fault]
    assert s["first_detection_time_ms"] == first
    assert s["detection_latency_ms"] == latency
    assert s["event_count_per_trial"]["median"] == float(events)
    assert s["recovery_latency_median_ms"] == 300
    assert s["recovery_time_median_ms"] == s["last_event_time_ms"] + 300


def test_limitation_scenario_zero(run: dict[str, Any]) -> None:
    s = run["scenarios"][LIMITATION_KEY]
    assert s["limitation"] is True
    assert s["detected"] == 0
    assert s["event_count_total"] == 0
    assert s["first_detection_time_ms"] is None
    assert s["bus_load_samples_flt"] == 4800
    assert s["counters_ref"]["bus_load_samples"] == 0
    assert s["control_false_alarms"] == 0
    assert s["state_converged_end"] == 200


def test_totals_summary(run: dict[str, Any]) -> None:
    tot = run["totals"]
    assert tot["target_scenarios"] == 16
    assert tot["target_trials"] == 3200
    assert tot["detected"] == 3200
    assert tot["detection_rate_pct"] == 100.0
    assert tot["wilson95_lower_pct"] == 99.8801
    assert tot["isolated"] == 3200
    assert tot["recovered"] == 3200
    assert tot["limitation_scenarios"] == 1
    assert tot["limitation_trials"] == 200
    assert tot["limitation_detected"] == 0
    assert tot["limitation_wilson95_upper_pct"] == 1.8845
    assert tot["control_trials"] == 3400
    assert tot["control_false_alarms"] == 0
    assert tot["control_false_rate_pct"] == 0.0
    assert tot["control_wilson95_upper_pct"] == 0.1129
    assert tot["fault_events"] == 47800
    assert tot["ops"] == 244800
    assert tot["checkpoints"] == 2080800
    assert tot["bus_load_samples_flt"] == 4800


def test_totals_counters(run: dict[str, Any]) -> None:
    ref = run["totals"]["counters_ref"]
    flt = run["totals"]["counters_flt"]
    assert ref["resets"] == flt["resets"] == 115600
    assert ref["nm_tx"] == 986000
    assert flt["nm_tx"] == 981800
    assert ref["nm_rx"] == 2958000
    assert flt["nm_rx"] == 2945400
    assert ref["arb_lost"] == 224400
    assert flt["arb_lost"] == 230400
    assert ref["rm_reenters"] == 0
    assert flt["rm_reenters"] == 3600
    assert ref["timeouts"] == 0
    assert flt["timeouts"] == 400
    assert ref["nm_tx_awb"] == 108800
    assert flt["nm_tx_awb"] == 109000
    assert ref["nm_tx_rmr"] == 289000
    assert flt["nm_tx_rmr"] == 290400
    assert ref["passive_wakes"] == 122400
    assert flt["passive_wakes"] == 122800
    assert ref["repeat_exits"] == 231200
    assert flt["repeat_exits"] == 233200
    assert ref["err_passive_enters"] == 13600
    assert flt["err_passive_enters"] == 13200
    assert ref["bus_load_samples"] == 0
    assert flt["bus_load_samples"] == 4800


def test_probe_vectors_regenerated(run: dict[str, Any]) -> None:
    probes = run["vectors"]["probe_vectors"]
    assert len(probes) == 25
    assert len({p["name"] for p in probes}) == 25
    assert probes == M.build_probe_vectors()
    by_name = {p["name"]: p["detail"] for p in probes}
    assert "TX 2A cbv=03 len=8" in by_name["wake_local_first_tx"]
    assert "ERR_PASSIVE 2A tec=0 rec=128" in by_name["rx_err_to_passive"]
    assert "A:RM/PASSIVE/tec=0/rec=157/req=1" in by_name["rx_err_decay_after_rx"]
    assert "RM_REENTER 2A" in by_name["fault_rmr_bit_stuck_rs"]


def test_trace_summary(run: dict[str, Any]) -> None:
    tr = run["vectors"]["trace"]
    assert tr["scenario"] == "rmr_bit_stuck_rs"
    assert tr["seed"] == 4132809988524511788
    assert tr["steps"] == 612
    assert tr["event_count"] == 16
    assert tr["fault_events"] == {"rmr_bit_stuck_rs": 16}
    assert tr["first_event_time_ms"] == 30100
    assert tr["last_event_time_ms"] == 31600
    assert tr["recovery_time_ms"] == 31900
    assert tr["recovery_latency_ms"] == 300
    assert tr["kinds"] == {"fault": 16, "phase": 17, "step": 612}
    rows = [e for e in tr["trace"] if e["kind"] == "fault"]
    assert len(rows) == 16
    assert rows[0] == {"t": 30100, "kind": "fault", "detail": "rmr_bit_stuck_rs"}


def test_replay_digest_match(run: dict[str, Any]) -> None:
    rp = run["vectors"]["replay"]
    assert rp["match"] is True
    assert rp["digest_a"] == rp["digest_b"]
    assert rp["seed"] == 4132809988524511788
    assert rp["digest_a"] == run["vectors"]["trace"]["state_digest_end"]


def test_same_seed_replay_timeline() -> None:
    spec = M.SCENARIO_BY_KEY["rmr_bit_stuck_rs"]
    faults = frozenset({spec.switch})
    f_start = spec.fault_start_ms
    f_end = spec.fault_end_ms
    a = M._run_timeline(12345, faults, f_start, f_end)
    b = M._run_timeline(12345, faults, f_start, f_end)
    assert a["state_digest_end"] == b["state_digest_end"]
    assert a["fault_counts"] == b["fault_counts"]
    assert a["counters_ref"] == b["counters_ref"]
    c = M._run_timeline(12346, faults, f_start, f_end)
    assert c["state_digest_end"] != a["state_digest_end"]


def test_run_without_faults_is_clean() -> None:
    raw = M._run_timeline(M._trial_seed(BASE_SEED, 3, 0), faults=EMPTY_FAULTS)
    assert raw["event_count"] == 0
    assert raw["checkpoints"] == 612
    assert raw["state_converged_end"] is True
    assert raw["ops"] == 72
    spec = M.SCENARIO_BY_KEY["awb_missing"]
    ctrl = M.run_control(spec, M._trial_seed(BASE_SEED, 5, 0), 0)
    assert ctrl["event_count"] == 0


# ── 게이트 ───────────────────────────────────────────────────────────────────


def test_gate_all_checks_pass(checks: list[dict[str, Any]]) -> None:
    failed = [c for c in checks if not c["ok"]]
    assert failed == []


def test_gate_check_counts(checks: list[dict[str, Any]]) -> None:
    assert len(checks) == 2333
    groups = G._group_summary(checks)
    assert groups == {
        "model": {"total": 193, "passed": 193},
        "normal": {"total": 158, "passed": 158},
        "scenario": {"total": 1856, "passed": 1856},
        "contract": {"total": 100, "passed": 100},
        "replay": {"total": 26, "passed": 26},
    }


def test_gate_fails_on_tampered_normal(run: dict[str, Any]) -> None:
    bad = copy.deepcopy(run)
    bad["normal"]["false_alarms"] = 1
    assert any(not c["ok"] for c in G.evaluate(bad))


def test_gate_fails_on_tampered_scenario(run: dict[str, Any]) -> None:
    bad = copy.deepcopy(run)
    bad["scenarios"]["awb_missing"]["detected"] = 199
    assert any(not c["ok"] for c in G.evaluate(bad))


def test_gate_fails_on_tampered_probe(run: dict[str, Any]) -> None:
    bad = copy.deepcopy(run)
    bad["vectors"]["probe_vectors"][0]["detail"] = "tampered"
    assert any(not c["ok"] for c in G.evaluate(bad))


def test_gate_fails_on_tampered_seed(run: dict[str, Any]) -> None:
    bad = copy.deepcopy(run)
    bad["vectors"]["seeds"]["base_seed"] = "1"
    assert any(not c["ok"] for c in G.evaluate(bad))


def test_gate_fails_on_tampered_totals(run: dict[str, Any]) -> None:
    bad = copy.deepcopy(run)
    bad["totals"]["detected"] = 3199
    assert any(not c["ok"] for c in G.evaluate(bad))


def test_gate_fails_on_tampered_trace(run: dict[str, Any]) -> None:
    bad = copy.deepcopy(run)
    bad["vectors"]["trace"]["first_event_time_ms"] = 30000
    assert any(not c["ok"] for c in G.evaluate(bad))


def test_gate_leaf_checks_collects_leaf() -> None:
    checks: list[dict[str, Any]] = []
    expected = {"a": 1, "b": [{"x": 2}]}
    G._leaf_checks(checks, "g", "root", expected, expected)
    assert all(c["ok"] for c in checks)
    ids = [c["id"] for c in checks]
    assert "root.__keys__" in ids
    assert "root.b.__len__" in ids
    assert "root.b[0].x" in ids


def test_gate_render_text_contains_verdict(run: dict[str, Any]) -> None:
    checks = G.evaluate(run)
    gate = {
        "checks": checks,
        "summary": {
            "passed": len(checks),
            "total": len(checks),
            "failed": 0,
            "verdict": "PASS",
            "groups": G._group_summary(checks),
        },
        "normal": run["normal"],
        "totals": run["totals"],
    }
    text = G.render_text(gate)
    assert "PASS" in text
    assert "2333/2333" in text
    assert "model: 193/193" in text
