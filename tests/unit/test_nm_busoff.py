"""차량 SW QA #29 — CAN NM 상태 전이·버스오프 복구 감독 단위 테스트.

모델(NM 상태 5종 · NM PDU 주기 500 ms · 반복 메시지 600 ms/200 ms · 타임아웃
1,500 ms · 대기 슬립 500 ms · 송신 오류 +8 × 4 · ERROR_PASSIVE 127 · BUS_OFF 255 ·
느린 복구 지연 400 ms · 복구 128개 열성 비트 열 · 결함 스위치 17종 · 감독관 epoch
분류), 시뮬레이션(17구간 612스텝 · 정상 3갈래 · 시나리오 16종 + 한계 1종 · 대조),
게이트(3,857검사)를 확인한다.
"""

from __future__ import annotations

import copy
from typing import Any

import pytest

from experiments.vehicle_sw.nm_busoff import gate_nm29 as G
from experiments.vehicle_sw.nm_busoff import nm_busoff_model as MD
from experiments.vehicle_sw.nm_busoff import nm_busoff_sim as M
from experiments.vehicle_sw.nm_busoff.nm_busoff_model import (
    ANOMALY_LATCH_MS,
    ARB_LOST_SAMPLES_PER_TX,
    BASE_SEED,
    BOFF_EARLY_PER_STEP,
    BOFF_PER_STEP,
    BOFF_RECOVER_SEQ,
    DEFAULT_TRIALS,
    DOMAIN_ORDER,
    EMPTY_FAULTS,
    ERR_BURST_COUNT,
    ERR_STATES,
    FAULT_DOMAINS,
    FAULT_SWITCHES,
    LIMITATION_KEY,
    NM_MSG_CYCLE_MS,
    NM_REPEAT_EARLY_MS,
    NM_REPEAT_MS,
    NM_STATES,
    NM_TIMEOUT_MS,
    NM_WAIT_BUS_SLEEP_MS,
    NODE_ADDR_POOL,
    OP_IDLE,
    OP_KINDS,
    PEER_ADDR_POOL,
    PHASE_STEPS,
    REC_PASSIVE_TH,
    SCENARIO_ORDER,
    SLOW_RECOVERY_DELAY_MS,
    STEP_MS,
    TEC_BUSOFF_TH,
    TEC_PASSIVE_TH,
    TEC_TX_ERR,
    TOTAL_MS,
    TOTAL_STEPS,
    WINDOW_END_STEP,
    WINDOW_START_STEP,
    NmMonitor,
    Segment,
    SplitMix64,
    classify_epoch,
    pick_identity,
    seed_for,
    wilson_interval_pct,
)

TARGET_KEYS = [s.key for s in M.SCENARIOS if not s.limitation]
LIMITATION_KEYS = [s.key for s in M.SCENARIOS if s.limitation]

WAKE_STEPS: list[tuple[int, tuple[str, int, int]]] = [(1, M._net_on())]
WAKE_RELEASE_STEPS: list[tuple[int, tuple[str, int, int]]] = [
    (1, M._net_on()),
    (2, M._net_off()),
]
RM_REENTER_STEPS: list[tuple[int, tuple[str, int, int]]] = [
    (1, M._net_on()),
    (2, M._net_off()),
    (8, M._peer(1)),
]
RESUME_STEPS: list[tuple[int, tuple[str, int, int]]] = [
    (1, M._net_on()),
    (2, M._net_off()),
    (8, M._net_on()),
]
PEER_RESET_STEPS: list[tuple[int, tuple[str, int, int]]] = [
    (1, M._net_on()),
    (2, M._peer(0)),
]
BUS_OFF_STEPS = M._bus_off_steps()


def _seg(
    steps: list[tuple[int, tuple[str, int, int]]],
    faults: tuple[str, ...] = (),
    until: int | None = None,
) -> Segment:
    seg = Segment(M.PROBE_IDENTITY)
    seg.faults = frozenset(faults)
    by_step = dict(steps)
    last = max((s for s, _ in steps), default=0)
    end = until if until is not None else last
    for k in range(end + 1):
        seg.step(by_step.get(k, M._IDLE), k)
    return seg


def _probe(
    steps: list[tuple[int, tuple[str, int, int]]],
    faults: tuple[str, ...] = (),
    until: int | None = None,
) -> tuple[str, str]:
    return M._probe_run(steps, faults=faults, until=until)


def _monitor_run(
    steps: list[tuple[int, tuple[str, int, int]]],
    faults: tuple[str, ...],
    until: int,
) -> NmMonitor:
    ref = Segment(M.PROBE_IDENTITY)
    flt = Segment(M.PROBE_IDENTITY)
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


@pytest.fixture(scope="module")
def run() -> dict[str, Any]:
    return M.run_experiment()


@pytest.fixture(scope="module")
def checks(run: dict[str, Any]) -> list[dict[str, Any]]:
    return G.evaluate(run)


# ── 결정론 PRNG · 시드 · 식별자 · Wilson ─────────────────────────────────────


def test_splitmix_known_vector() -> None:
    assert SplitMix64(0).next_u64() == 0xE220A8397B1DCDAF
    assert SplitMix64(1).next_u64() == 0x910A2DEC89025CC1
    assert SplitMix64(BASE_SEED).next_u64() == 0x8F5400993C1A98EF


def test_splitmix_deterministic() -> None:
    a = SplitMix64(12345)
    b = SplitMix64(12345)
    assert a.next_u64() == 0x22118258A9D111A0
    assert b.next_u64() == 0x22118258A9D111A0
    assert [a.next_u64() for _ in range(5)] == [b.next_u64() for _ in range(5)]


def test_seed_for_vectors() -> None:
    assert f"{seed_for(BASE_SEED, 0):016X}" == "14D78DE3710FB322"
    assert f"{seed_for(BASE_SEED, 1):016X}" == "83B79EFAFEF629C3"


def test_seed_for_distinct() -> None:
    values = {seed_for(BASE_SEED, salt) for salt in range(200)}
    assert len(values) == 200


def test_pick_identity_shape() -> None:
    ident = pick_identity(1234)
    assert ident.node_addr in NODE_ADDR_POOL
    assert ident.peer_addr in PEER_ADDR_POOL
    assert 0x400 <= ident.nm_id <= 0x4FF
    assert 0 <= ident.vin_tag <= 0xFFFF
    assert set(ident.as_dict()) == {"node_addr", "peer_addr", "nm_id", "vin_tag"}
    assert ident.as_dict() == {
        "node_addr": "31",
        "peer_addr": "22",
        "nm_id": "41E",
        "vin_tag": "D33B",
    }


def test_pick_identity_vectors() -> None:
    assert pick_identity(BASE_SEED).as_dict() == {
        "node_addr": "31",
        "peer_addr": "25",
        "nm_id": "460",
        "vin_tag": "5510",
    }
    assert pick_identity(2117290152325032031).as_dict() == {
        "node_addr": "21",
        "peer_addr": "22",
        "nm_id": "423",
        "vin_tag": "82A2",
    }


def test_pick_identity_deterministic() -> None:
    assert pick_identity(77).as_dict() == pick_identity(77).as_dict()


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
    assert MD.MODULE_NUMBER == 29
    assert MD.EXPERIMENT == "vehicle_sw/nm_busoff"
    assert MD.BASE_SEED == BASE_SEED == 20261252
    assert MD.DEFAULT_TRIALS == DEFAULT_TRIALS == 200
    assert STEP_MS == 100
    assert PHASE_STEPS == 36
    assert MD.NUM_PHASES == 17
    assert TOTAL_STEPS == 612
    assert TOTAL_MS == 61200
    assert (WINDOW_START_STEP, WINDOW_END_STEP) == (7, 29)
    assert ANOMALY_LATCH_MS == 300


def test_timer_constants() -> None:
    assert (NM_MSG_CYCLE_MS, NM_REPEAT_MS, NM_REPEAT_EARLY_MS) == (500, 600, 200)
    assert (NM_TIMEOUT_MS, NM_WAIT_BUS_SLEEP_MS, SLOW_RECOVERY_DELAY_MS) == (
        1500,
        500,
        400,
    )
    assert MD.NM_MSG_CYCLE_STEPS == 5
    assert MD.NM_REPEAT_STEPS == 6
    assert MD.NM_REPEAT_EARLY_STEPS == 2
    assert MD.NM_TIMEOUT_STEPS == 15
    assert MD.NM_WAIT_BUS_SLEEP_STEPS == 5
    assert MD.SLOW_RECOVERY_STEPS == 4


def test_error_confinement_constants() -> None:
    assert (TEC_TX_ERR, ERR_BURST_COUNT) == (8, 4)
    assert (TEC_PASSIVE_TH, TEC_BUSOFF_TH, REC_PASSIVE_TH) == (127, 255, 127)
    assert (BOFF_RECOVER_SEQ, BOFF_PER_STEP, BOFF_EARLY_PER_STEP) == (128, 16, 32)
    assert ARB_LOST_SAMPLES_PER_TX == 4
    assert BOFF_RECOVER_SEQ // BOFF_PER_STEP == 8
    assert BOFF_RECOVER_SEQ // BOFF_EARLY_PER_STEP == 4


def test_states() -> None:
    assert NM_STATES == ("BS", "PBS", "RM", "NO", "RS")
    assert ERR_STATES == ("ACTIVE", "PASSIVE", "BUS_OFF")


def test_title_shape() -> None:
    assert MD.TITLE.startswith("차량 SW QA #29: ")
    assert 35 <= len(MD.TITLE) <= 45
    assert "[" not in MD.TITLE and "]" not in MD.TITLE
    for banned in ("TEO", "피클", "블루밍", "비서실", "면접", "포트폴리오"):
        assert banned not in MD.TITLE


def test_scenario_order_shape() -> None:
    assert len(SCENARIO_ORDER) == 17
    assert len(set(SCENARIO_ORDER)) == 17
    assert SCENARIO_ORDER[0] == "wake_ignored"
    assert SCENARIO_ORDER[-1] == LIMITATION_KEY


def test_domain_order_covers_fault_domains() -> None:
    assert DOMAIN_ORDER == ("WAKE", "REPEAT", "SLEEP", "RX", "CONFINE", "RECOVER")
    assert set(FAULT_DOMAINS.values()) == set(DOMAIN_ORDER)
    assert len(FAULT_DOMAINS) == 16
    assert set(FAULT_SWITCHES) == set(SCENARIO_ORDER)
    assert LIMITATION_KEY not in FAULT_DOMAINS


def test_op_kinds() -> None:
    assert set(OP_KINDS) == {
        "RESET",
        "NET_REQ_ON",
        "NET_REQ_OFF",
        "PEER_NM",
        "ERR_BURST",
        "IDLE",
    }
    assert len(OP_KINDS) == 6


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
        assert 3 <= sum(1 for op in script if op[0] != OP_IDLE) <= 12


# ── 모델 — 정상 흐름 ─────────────────────────────────────────────────────────


def test_wake_local_rm() -> None:
    obs, st = _probe(WAKE_STEPS, until=3)
    assert obs == "@1 WAKE local state=RM ; @1 NM_TX rm=1 state=RM"
    assert st == "nm=RM err=ACTIVE tec=0 rec=0 req=1 boff=0"


def test_wake_repeat_exit_to_normal() -> None:
    obs, st = _probe(WAKE_STEPS, until=8)
    assert obs == (
        "@1 WAKE local state=RM ; @1 NM_TX rm=1 state=RM ; "
        "@6 NM_TX rm=1 state=RM ; @7 REPEAT_EXIT to=NO"
    )
    assert st == "nm=NO err=ACTIVE tec=0 rec=0 req=1 boff=0"


def test_wake_repeat_exit_to_ready_sleep() -> None:
    obs, st = _probe(WAKE_RELEASE_STEPS, until=9)
    assert "@7 REPEAT_EXIT to=RS" in obs
    assert st == "nm=RS err=ACTIVE tec=0 rec=0 req=0 boff=0"


def test_passive_wake() -> None:
    obs, st = _probe([(1, M._peer(1))], until=8)
    assert obs.startswith("@1 NM_RX rm=1 ; @1 WAKE passive state=RM ; ")
    assert "@1 NM_TX rm=1 state=RM" in obs
    assert "@7 REPEAT_EXIT to=RS" in obs
    assert st == "nm=RS err=ACTIVE tec=0 rec=0 req=0 boff=0"


def test_rm_reenter_in_ready_sleep() -> None:
    obs, st = _probe(RM_REENTER_STEPS, until=10)
    assert "@7 REPEAT_EXIT to=RS" in obs
    assert "@8 NM_RX rm=1 ; @8 RM_REENTER state=RM ; @8 NM_TX rm=1 state=RM" in obs
    assert st == "nm=RM err=ACTIVE tec=0 rec=0 req=0 boff=0"


def test_resume_from_ready_sleep() -> None:
    obs, st = _probe(RESUME_STEPS, until=10)
    assert "@7 REPEAT_EXIT to=RS" in obs
    assert "@8 RESUME state=NO" in obs
    assert st == "nm=NO err=ACTIVE tec=0 rec=0 req=1 boff=0"


def test_timeout_to_bus_sleep() -> None:
    obs, st = _probe(WAKE_RELEASE_STEPS, until=23)
    assert "@16 NM_TMO state=PBS" in obs
    assert "@21 SLEEP_ENTER state=BS" in obs
    assert st == "nm=BS err=ACTIVE tec=0 rec=0 req=0 boff=0"


def test_peer_resets_timeout() -> None:
    obs, st = _probe(PEER_RESET_STEPS, until=18)
    assert "@2 NM_RX rm=0" in obs
    assert "@17 NM_TMO state=PBS" in obs
    assert st == "nm=PBS err=ACTIVE tec=0 rec=0 req=1 boff=0"


def test_bus_off_recover_timeline() -> None:
    obs, st = _probe(BUS_OFF_STEPS, until=28)
    assert "@10 ERR_PASSIVE tec=128" in obs
    assert "@14 BUSOFF tec=256" in obs
    assert "@25 BOFF_RECOVER seq=128" in obs
    assert "@27 NM_TMO state=PBS" in obs
    assert "@16 NM_TX" not in obs
    assert "@26 NM_TX" not in obs
    assert st == "nm=PBS err=ACTIVE tec=0 rec=0 req=1 boff=0"


# ── 모델 — 결함 16종 + 한계 1종 ──────────────────────────────────────────────


def test_fault_wake_ignored() -> None:
    obs, st = _probe([(7, M._net_on())], faults=("wake_ignored",), until=10)
    assert obs == "-"
    assert st == "nm=BS err=ACTIVE tec=0 rec=0 req=1 boff=0"


def test_fault_wake_skips_repeat_message() -> None:
    obs, st = _probe(
        [(7, M._net_on())],
        faults=("wake_skips_repeat_message",),
        until=10,
    )
    assert obs == "@7 WAKE local state=NO ; @7 NM_TX rm=0 state=NO"
    assert st.startswith("nm=NO ")


def test_fault_repeat_message_not_exited() -> None:
    obs, st = _probe(WAKE_STEPS, faults=("repeat_message_not_exited",), until=14)
    assert "@11 NM_TX rm=1 state=RM" in obs
    assert "REPEAT_EXIT" not in obs
    assert st.startswith("nm=RM ")


def test_fault_repeat_message_exits_early() -> None:
    obs, st = _probe(WAKE_STEPS, faults=("repeat_message_exits_early",), until=10)
    assert "@3 REPEAT_EXIT to=NO" in obs
    assert "@6 NM_TX rm=0 state=NO" in obs
    assert "REPEAT_EXIT to=NO ; @6" in obs


def test_fault_repeat_bit_tx_missing() -> None:
    obs, st = _probe(WAKE_STEPS, faults=("repeat_bit_tx_missing",), until=8)
    assert "@1 NM_TX rm=0 state=RM" in obs
    assert "rm=1" not in obs
    assert "@7 REPEAT_EXIT to=NO" in obs
    assert st.startswith("nm=NO ")


def test_fault_ready_sleep_request_ignored() -> None:
    obs, st = _probe(
        [(1, M._net_on()), (8, M._net_off())],
        faults=("ready_sleep_request_ignored",),
        until=9,
    )
    assert "@7 REPEAT_EXIT to=NO" in obs
    assert "RELEASE" not in obs
    assert st == "nm=NO err=ACTIVE tec=0 rec=0 req=0 boff=0"


def test_fault_nm_timeout_not_entered() -> None:
    obs, st = _probe(
        WAKE_STEPS,
        faults=("nm_timeout_not_entered",),
        until=20,
    )
    assert "@7 REPEAT_EXIT to=NO" in obs
    assert "NM_TMO" not in obs
    assert "@16 NM_TX rm=0 state=NO" in obs
    assert st.startswith("nm=NO ")


def test_fault_bus_sleep_still_transmits() -> None:
    obs, st = _probe(
        WAKE_RELEASE_STEPS,
        faults=("bus_sleep_still_transmits",),
        until=28,
    )
    assert "@21 SLEEP_ENTER state=BS" in obs
    assert "@26 NM_TX rm=0 state=BS" in obs
    assert st == "nm=BS err=ACTIVE tec=0 rec=0 req=0 boff=0"


def test_fault_passive_wakeup_ignored() -> None:
    obs, st = _probe(
        [(1, M._peer(1))],
        faults=("passive_wakeup_ignored",),
        until=4,
    )
    assert obs == "@1 NM_RX rm=1"
    assert st == "nm=BS err=ACTIVE tec=0 rec=0 req=0 boff=0"


def test_fault_repeat_bit_ignored_in_ready_sleep() -> None:
    obs, st = _probe(
        RM_REENTER_STEPS,
        faults=("repeat_bit_ignored_in_ready_sleep",),
        until=10,
    )
    assert "@7 REPEAT_EXIT to=RS" in obs
    assert "@8 NM_RX rm=1" in obs
    assert "RM_REENTER" not in obs
    assert st.startswith("nm=RS ")


def test_fault_nm_rx_not_resetting_timeout() -> None:
    obs, st = _probe(
        PEER_RESET_STEPS,
        faults=("nm_rx_not_resetting_timeout",),
        until=18,
    )
    assert "@16 NM_TMO state=PBS" in obs
    assert st == "nm=PBS err=ACTIVE tec=0 rec=0 req=1 boff=0"


def test_fault_error_passive_not_entered() -> None:
    obs, st = _probe(
        BUS_OFF_STEPS,
        faults=("error_passive_not_entered",),
        until=15,
    )
    assert "ERR_PASSIVE" not in obs
    assert "@14 BUSOFF tec=256" in obs
    assert st == "nm=NO err=BUS_OFF tec=256 rec=0 req=1 boff=0"


def test_fault_bus_off_not_entered() -> None:
    obs, st = _probe(
        BUS_OFF_STEPS,
        faults=("bus_off_not_entered",),
        until=18,
    )
    assert "@10 ERR_PASSIVE tec=128" in obs
    assert "BUSOFF" not in obs
    assert "@16 NM_TMO state=PBS" in obs
    assert st == "nm=PBS err=PASSIVE tec=256 rec=0 req=1 boff=0"


def test_fault_bus_off_tx_allowed() -> None:
    obs, st = _probe(
        BUS_OFF_STEPS,
        faults=("bus_off_tx_allowed",),
        until=22,
    )
    assert "@14 BUSOFF tec=256" in obs
    assert "@16 NM_TX rm=0 state=NO" in obs
    assert "@21 NM_TX rm=0 state=NO" in obs
    assert st == "nm=NO err=BUS_OFF tec=256 rec=0 req=1 boff=80"


def test_fault_recovery_early() -> None:
    obs, st = _probe(BUS_OFF_STEPS, faults=("recovery_early",), until=23)
    assert "@21 BOFF_RECOVER seq=128" in obs
    assert "@23 NM_TMO state=PBS" in obs
    assert st == "nm=PBS err=ACTIVE tec=0 rec=0 req=1 boff=0"


def test_fault_slow_recovery_delay_skipped() -> None:
    obs, st = _probe(
        BUS_OFF_STEPS,
        faults=("slow_recovery_delay_skipped",),
        until=22,
    )
    assert "@21 BOFF_RECOVER seq=128" in obs
    assert "NM_TMO" not in obs
    assert st == "nm=NO err=ACTIVE tec=0 rec=0 req=1 boff=0"


def test_limit_counter_without_output_change() -> None:
    plain = _seg(WAKE_STEPS, until=8)
    limited = _seg(WAKE_STEPS, faults=(LIMITATION_KEY,), until=8)
    assert limited.state_key() == plain.state_key()
    assert limited.outputs == plain.outputs
    assert plain.counters["arb_lost_samples"] == 0
    assert limited.counters["arb_lost_samples"] == 8
    assert limited.counters["nm_tx"] == 2


def test_no_fault_counters_baseline() -> None:
    seg = _seg(WAKE_STEPS, until=8)
    assert seg.counters["local_wakes"] == 1
    assert seg.counters["nm_tx"] == 2
    assert seg.counters["nm_tx_rm1"] == 2
    assert seg.counters["repeat_exits"] == 1
    assert seg.counters["timeouts"] == 0
    assert seg.counters["busoff_enters"] == 0
    assert seg.counters["sleep_enters"] == 0


def test_bus_off_counters() -> None:
    seg = _seg(BUS_OFF_STEPS, until=28)
    assert seg.counters["tx_error_bursts"] == 8
    assert seg.counters["tx_errors"] == 32
    assert seg.counters["err_passive_enters"] == 1
    assert seg.counters["busoff_enters"] == 1
    assert seg.counters["busoff_recovers"] == 1
    assert seg.counters["nm_tx"] == 3
    assert seg.counters["timeouts"] == 1


def test_bus_off_freeze_shifts_deadlines() -> None:
    seg = Segment(M.PROBE_IDENTITY)
    by_step = dict(BUS_OFF_STEPS)
    for k in range(26):
        seg.step(by_step.get(k, M._IDLE), k)
    assert seg.timeout_deadline == 27
    assert seg.cycle_deadline == 27
    assert seg.boff_count == 0


# ── 감독관 · 사유 분류 ───────────────────────────────────────────────────────

SCENARIO_FAULTS: list[tuple[str, int, int]] = [
    ("wake_ignored", 700, 21),
    ("wake_skips_repeat_message", 4300, 7),
    ("repeat_message_not_exited", 8500, 16),
    ("repeat_message_exits_early", 11700, 5),
    ("repeat_bit_tx_missing", 15100, 2),
    ("ready_sleep_request_ignored", 18800, 21),
    ("nm_timeout_not_entered", 23300, 12),
    ("bus_sleep_still_transmits", 27900, 1),
    ("passive_wakeup_ignored", 29500, 22),
    ("repeat_bit_ignored_in_ready_sleep", 34100, 9),
    ("nm_rx_not_resetting_timeout", 37700, 12),
    ("error_passive_not_entered", 40600, 4),
    ("bus_off_not_entered", 44600, 15),
    ("bus_off_tx_allowed", 48400, 2),
    ("recovery_early", 52200, 11),
    ("slow_recovery_delay_skipped", 55400, 15),
]


@pytest.mark.parametrize(("fault", "first", "events"), SCENARIO_FAULTS)
def test_classify_each_scenario_fault(fault: str, first: int, events: int) -> None:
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
    assert raw["counters_ref"]["arb_lost_samples"] == 0
    assert raw["counters_flt"]["arb_lost_samples"] == 20


def test_classify_only_when_epoch_closes() -> None:
    mon = _monitor_run(
        BUS_OFF_STEPS,
        ("error_passive_not_entered",),
        15,
    )
    assert mon.fault_counts == {"error_passive_not_entered": 4}
    assert mon.fault_times == {"error_passive_not_entered": 1000}
    assert mon.closed_times == [1400]
    assert mon.first_mismatch_t == 1000
    assert mon.last_mismatch_t == 1300
    assert mon.epoch_count == 1


def test_classify_unknown_fallback() -> None:
    rows: list[MD.EpochRow] = [
        (
            100,
            ("X",),
            ("Y",),
            "nm=BS err=ACTIVE tec=0 rec=0 req=0 boff=0",
            "nm=BS err=ACTIVE tec=0 rec=0 req=0 boff=0",
        )
    ]
    assert classify_epoch("IDLE", rows) == "unclassified_mismatch"


def test_classify_empty_rows() -> None:
    assert classify_epoch("IDLE", []) is None


def test_monitor_active_domains() -> None:
    mon = _monitor_run(BUS_OFF_STEPS, ("recovery_early",), 28)
    assert mon.active_domains() == ("RECOVER",)
    assert mon.fault_counts == {"recovery_early": 11}
    assert mon.first_mismatch_t == 1800
    assert mon.epoch_count == 1


def test_monitor_no_event_when_equal() -> None:
    mon = NmMonitor()
    view = _seg(WAKE_STEPS, until=2).view()
    assert mon.checkpoint(100, "IDLE", ref_view=view, flt_view=view) == []
    assert mon.fault_log == []
    assert mon.checkpoints == 1


def test_format_view_and_probe() -> None:
    seg = _seg(WAKE_STEPS, until=1)
    assert MD.format_probe(seg.view()) == "WAKE local state=RM + NM_TX rm=1 state=RM"
    assert "nm=RM err=ACTIVE tec=0 rec=0 req=1 boff=0" in MD.format_view(seg.view())
    empty = Segment(M.PROBE_IDENTITY)
    assert MD.format_probe(empty.view()) == "-"


# ── 시뮬레이션 — 정상 3갈래 ──────────────────────────────────────────────────


def test_schedule_ops_and_idle_counts(run: dict[str, Any]) -> None:
    usage = run["vectors"]["policy"]["schedule"]
    assert usage["op_steps"] == 142
    assert usage["idle_steps"] == 470
    assert usage["op_steps"] + usage["idle_steps"] == TOTAL_STEPS


def test_normal_suite_summary(run: dict[str, Any]) -> None:
    n = run["normal"]
    assert n["trials"] == 600
    assert n["false_alarms"] == 0
    assert n["false_positive_rate_pct"] == 0.0
    assert n["wilson95_upper_pct"] == 0.6362
    assert n["ops_total"] == 56800
    assert n["checkpoints_total"] == 244800
    assert n["event_count_total"] == 0


@pytest.mark.parametrize(
    ("family", "ops", "checkpoints", "ops_per_trial"),
    [
        ("normal_full_flow", 28400, 122400, 142),
        ("normal_wake_repeat", 7000, 36000, 35),
        ("normal_sleep_confine", 21400, 86400, 107),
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
    assert c["resets"] == 13600
    assert c["local_wakes"] == 6400
    assert c["passive_wakes"] == 400
    assert c["rm_reenters"] == 800
    assert c["repeat_exits"] == 7600
    assert c["resumes"] == 0
    assert c["releases"] == 1600
    assert c["timeouts"] == 3200
    assert c["sleep_enters"] == 1200
    assert c["nm_tx"] == 30400
    assert c["nm_tx_rm1"] == 15200
    assert c["nm_rx"] == 18800
    assert c["tx_error_bursts"] == 16000
    assert c["tx_errors"] == 64000
    assert c["err_passive_enters"] == 2000
    assert c["busoff_enters"] == 2000
    assert c["busoff_recovers"] == 2000
    assert c["arb_lost_samples"] == 0


def test_normal_phases_partition() -> None:
    wake = set(M.NORMAL_PHASES["normal_wake_repeat"])
    sleep = set(M.NORMAL_PHASES["normal_sleep_confine"])
    assert wake | sleep == set(SCENARIO_ORDER)
    assert wake & sleep == set()
    assert len(wake) == 5
    assert len(sleep) == 12


# ── 시뮬레이션 — 시나리오 17종 · 총계 ────────────────────────────────────────


def test_all_target_scenarios_detected(run: dict[str, Any]) -> None:
    for key in TARGET_KEYS:
        s = run["scenarios"][key]
        assert s["trials"] == DEFAULT_TRIALS
        assert s["detected"] == DEFAULT_TRIALS
        assert s["isolated"] == DEFAULT_TRIALS
        assert s["recovered"] == DEFAULT_TRIALS
        assert s["extra_reasons"] == []
        assert s["control_false_alarms"] == 0
        assert s["out_of_window_false_alarm_trials"] == 0
        assert s["state_converged_end"] == DEFAULT_TRIALS
        assert s["blast_radius"] == 1
        assert s["affected_domains"] == [FAULT_DOMAINS[key]]
        assert s["distinct_digests"] == DEFAULT_TRIALS


@pytest.mark.parametrize(
    ("key", "first", "recovery", "event_total"),
    [
        ("wake_ignored", 700, 3000, 4200),
        ("wake_skips_repeat_message", 4300, 5200, 1400),
        ("repeat_message_not_exited", 8500, 10300, 3200),
        ("repeat_message_exits_early", 11700, 12400, 1000),
        ("repeat_bit_tx_missing", 15100, 15900, 400),
        ("ready_sleep_request_ignored", 18800, 21100, 4200),
        ("nm_timeout_not_entered", 23300, 24700, 2400),
        ("bus_sleep_still_transmits", 27900, 28200, 200),
        ("passive_wakeup_ignored", 29500, 31900, 4400),
        ("repeat_bit_ignored_in_ready_sleep", 34100, 35400, 1800),
        ("nm_rx_not_resetting_timeout", 37700, 39100, 2400),
        ("error_passive_not_entered", 40600, 41200, 800),
        ("bus_off_not_entered", 44600, 46300, 3000),
        ("bus_off_tx_allowed", 48400, 49200, 400),
        ("recovery_early", 52200, 53500, 2200),
        ("slow_recovery_delay_skipped", 55400, 57100, 3000),
    ],
)
def test_scenario_timing_vectors(
    run: dict[str, Any],
    key: str,
    first: int,
    recovery: int,
    event_total: int,
) -> None:
    s = run["scenarios"][key]
    assert s["first_detection_time_ms"] == first
    assert s["recovery_time_median_ms"] == recovery
    assert s["event_count_total"] == event_total
    assert s["fault_counts_total"] == {key: event_total}


@pytest.mark.parametrize(
    ("key", "latency"),
    [
        ("wake_ignored", 0),
        ("wake_skips_repeat_message", 0),
        ("repeat_message_not_exited", 600),
        ("repeat_message_exits_early", 200),
        ("repeat_bit_tx_missing", 0),
        ("ready_sleep_request_ignored", 100),
        ("nm_timeout_not_entered", 1000),
        ("bus_sleep_still_transmits", 2000),
        ("passive_wakeup_ignored", 0),
        ("repeat_bit_ignored_in_ready_sleep", 1000),
        ("nm_rx_not_resetting_timeout", 1000),
        ("error_passive_not_entered", 300),
        ("bus_off_not_entered", 700),
        ("bus_off_tx_allowed", 900),
        ("recovery_early", 1100),
        ("slow_recovery_delay_skipped", 700),
    ],
)
def test_scenario_detection_latencies(
    run: dict[str, Any], key: str, latency: int
) -> None:
    s = run["scenarios"][key]
    assert s["detection_latency_ms"] == latency
    assert s["first_detection_time_ms"] - s["fault_start_ms"] == latency


def test_limitation_scenario_zero(run: dict[str, Any]) -> None:
    s = run["scenarios"][LIMITATION_KEY]
    assert s["limitation"] is True
    assert s["detected"] == 0
    assert s["event_count_total"] == 0
    assert s["first_detection_time_ms"] is None
    assert s["recovered"] == DEFAULT_TRIALS
    assert s["blast_radius"] == 0
    assert s["arb_lost_samples_flt"] == 4000
    assert s["fault_counts_total"] == {}
    assert s["counters_ref"]["arb_lost_samples"] == 0


def test_totals_summary(run: dict[str, Any]) -> None:
    t = run["totals"]
    assert t["target_scenarios"] == 16
    assert t["target_trials"] == 3200
    assert t["detected"] == 3200
    assert t["detection_rate_pct"] == 100.0
    assert t["wilson95_lower_pct"] == 99.8801
    assert t["isolated"] == 3200
    assert t["recovered"] == 3200
    assert t["limitation_scenarios"] == 1
    assert t["limitation_trials"] == 200
    assert t["limitation_detected"] == 0
    assert t["limitation_wilson95_upper_pct"] == 1.8845
    assert t["control_trials"] == 3400
    assert t["control_false_alarms"] == 0
    assert t["control_wilson95_upper_pct"] == 0.1129
    assert t["fault_events"] == 35000
    assert t["ops"] == 482800
    assert t["checkpoints"] == 2080800
    assert t["arb_lost_samples_flt"] == 4000


def test_totals_counters(run: dict[str, Any]) -> None:
    ref = run["totals"]["counters_ref"]
    flt = run["totals"]["counters_flt"]
    assert ref["resets"] == flt["resets"] == 115600
    assert ref["local_wakes"] == 54400
    assert flt["local_wakes"] == 54200
    assert ref["passive_wakes"] == flt["passive_wakes"] == 3400
    assert ref["rm_reenters"] == 6800
    assert flt["rm_reenters"] == 6600
    assert ref["repeat_exits"] == 64600
    assert flt["repeat_exits"] == 63600
    assert ref["releases"] == 13600
    assert flt["releases"] == 13400
    assert ref["resumes"] == flt["resumes"] == 0
    assert ref["timeouts"] == 27200
    assert flt["timeouts"] == 27000
    assert ref["sleep_enters"] == 10200
    assert flt["sleep_enters"] == 10400
    assert ref["nm_tx"] == 258400
    assert flt["nm_tx"] == 257400
    assert ref["nm_tx_rm1"] == 129200
    assert flt["nm_tx_rm1"] == 127600
    assert ref["nm_rx"] == flt["nm_rx"] == 159800
    assert ref["tx_error_bursts"] == flt["tx_error_bursts"] == 136000
    assert ref["tx_errors"] == flt["tx_errors"] == 544000
    assert ref["err_passive_enters"] == 17000
    assert flt["err_passive_enters"] == 16800
    assert ref["busoff_enters"] == 17000
    assert flt["busoff_enters"] == 16800
    assert ref["busoff_recovers"] == 17000
    assert flt["busoff_recovers"] == 16800
    assert ref["arb_lost_samples"] == 0
    assert flt["arb_lost_samples"] == 4000


def test_probe_vectors_regenerated(run: dict[str, Any]) -> None:
    probes = run["vectors"]["probe_vectors"]
    assert len(probes) == 27
    assert M.build_probe_vectors() == probes
    by_name = {row["name"]: row["detail"] for row in probes}
    assert by_name["empty_view"] == (
        "- || nm=BS err=ACTIVE tec=0 rec=0 req=0 boff=0"
    )
    assert by_name["wake_local_cycle"].startswith(
        "@1 WAKE local state=RM ; @1 NM_TX rm=1 state=RM ; @6 NM_TX rm=1 state=RM"
    )
    assert "@25 BOFF_RECOVER seq=128" in by_name["bus_off_recover"]
    assert "@14 BUSOFF tec=256" in by_name["fault_bus_off_tx_allowed"]
    assert "@21 BOFF_RECOVER seq=128" in by_name["fault_recovery_early"]
    assert (
        by_name["fault_limit_arbitration_lost"] == by_name["wake_local_cycle"]
    )


def test_trace_summary(run: dict[str, Any]) -> None:
    trace = run["vectors"]["trace"]
    assert trace["scenario"] == "recovery_early"
    assert trace["steps"] == 612
    assert trace["event_count"] == 11
    assert trace["fault_events"] == {"recovery_early": 11}
    assert trace["kinds"] == {"fault": 11, "phase": 17, "step": 612}
    assert trace["first_event_time_ms"] == 52200
    assert trace["last_event_time_ms"] == 53200
    assert trace["recovery_time_ms"] == 53500
    assert trace["recovery_latency_ms"] == 300
    assert trace["state_digest_end"] == "96af8e67a24a670c"
    assert trace["first_phase"] == "wake_ignored"


def test_replay_digest_match(run: dict[str, Any]) -> None:
    rep = run["vectors"]["replay"]
    assert rep["match"] is True
    assert rep["digest_a"] == rep["digest_b"] == "96af8e67a24a670c"
    assert rep["scenario"] == "recovery_early"
    assert rep["seed"] == 2117290152325032031


def test_distinct_digests_per_scenario(run: dict[str, Any]) -> None:
    digests = {run["scenarios"][key]["state_digest_end"] for key in SCENARIO_ORDER}
    assert len(digests) == 17


def test_same_seed_replay_timeline() -> None:
    spec = M.SCENARIO_BY_KEY[M.TRACE_SCENARIO]
    a = M._run_timeline(
        2117290152325032031,
        faults=frozenset({spec.switch}),
        f_start=spec.fault_start_ms,
        f_end=spec.fault_end_ms,
    )
    b = M._run_timeline(
        2117290152325032031,
        faults=frozenset({spec.switch}),
        f_start=spec.fault_start_ms,
        f_end=spec.fault_end_ms,
    )
    assert a["state_digest_end"] == b["state_digest_end"]
    assert a["event_count"] == b["event_count"] == 11
    assert a["first_event_time_ms"] == 52200
    assert a["recovered"] is True


def test_run_without_faults_is_clean() -> None:
    raw = M._run_timeline(12345, faults=EMPTY_FAULTS, phases=M.ALL_PHASES)
    assert raw["event_count"] == 0
    assert raw["state_converged_end"] is True
    assert raw["recovered"] is True
    assert raw["first_event_time_ms"] is None
    assert raw["ops"] == 142
    assert raw["op_counts"][OP_IDLE] == TOTAL_STEPS - 142
    assert raw["checkpoints"] == TOTAL_STEPS


# ── 게이트 ───────────────────────────────────────────────────────────────────


def test_gate_all_checks_pass(checks: list[dict[str, Any]]) -> None:
    failed = [c for c in checks if not c["ok"]]
    assert failed == []


def test_gate_check_counts(checks: list[dict[str, Any]]) -> None:
    summary = G._group_summary(checks)
    assert summary["model"]["total"] == 201
    assert summary["normal"]["total"] == 172
    assert summary["scenario"]["total"] == 1723
    assert summary["contract"]["total"] == 1742
    assert summary["replay"]["total"] == 19
    assert len(checks) == 3857
    assert all(row["passed"] == row["total"] for row in summary.values())


def test_gate_fails_on_tampered_normal(run: dict[str, Any]) -> None:
    tampered = copy.deepcopy(run)
    tampered["normal"]["false_alarms"] = 1
    result = G.evaluate(tampered)
    assert any(not c["ok"] and c["group"] == "normal" for c in result)


def test_gate_fails_on_tampered_scenario(run: dict[str, Any]) -> None:
    tampered = copy.deepcopy(run)
    key = TARGET_KEYS[0]
    tampered["scenarios"][key]["detected"] = 199
    result = G.evaluate(tampered)
    assert any(not c["ok"] and c["group"] == "scenario" for c in result)
    assert any(not c["ok"] and c["group"] == "contract" for c in result)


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
    assert any(not c["ok"] and c["group"] == "contract" for c in result)


def test_gate_leaf_checks_collects_leaf() -> None:
    collected: list[dict[str, Any]] = []
    G._leaf_checks(
        collected,
        "contract",
        "x",
        {"a": 1, "b": [1, 2]},
        {"a": 1, "b": [1, 2]},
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
    assert "PASS (3857/3857)" in text
    assert "| arbitration_lost_unobservable | 0/200 |" in text
