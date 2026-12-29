"""차량 SW QA #28 — DoIP 진단 라우팅·P2/P2* 응답 타임아웃 감독 단위 테스트.

모델(라우팅 활성화 0x0005/0x0006 · 2단계 활성화 0x11 · 진단 메시지 0x8001 ·
ACK/NACK 0x8002/0x8003 · UDS P2 200 ms · P2* 1,500 ms · NRC 0x78 상한 5회 ·
결함 스위치 17종 · 감독관 epoch 분류), 시뮬레이션(17구간 612스텝 · 정상 3갈래 ·
시나리오 16종 + 한계 1종 · 대조), 게이트(4,245검사)를 확인한다.
"""

from __future__ import annotations

import copy
from typing import Any

import pytest

from experiments.vehicle_sw.doip_diag_p2 import doip_p2_model as MD
from experiments.vehicle_sw.doip_diag_p2 import doip_p2_sim as M
from experiments.vehicle_sw.doip_diag_p2 import gate_doip28 as G
from experiments.vehicle_sw.doip_diag_p2.doip_p2_model import (
    ANOMALY_LATCH_MS,
    BASE_SEED,
    BCM_LA,
    DEFAULT_TRIALS,
    DID_POOL_NOTE,
    DIDS,
    DOMAIN_ORDER,
    ECM_LA,
    EMPTY_FAULTS,
    FAULT_DOMAINS,
    FAULT_SWITCHES,
    GATEWAY_LA,
    LIMITATION_KEY,
    NACK_INVALID_SA,
    NACK_UNKNOWN_TARGET,
    NODE_NAME_BY_LA,
    NRC_RESPONSE_PENDING,
    NUM_PHASES,
    OP_IDLE,
    OP_KINDS,
    P2_MS,
    P2STAR_MS,
    PENDING_MAX,
    PHASE_STEPS,
    RA_CODE_CONFIRM,
    RA_CODE_SUCCESS,
    RA_CODE_UNSUPPORTED_TYPE,
    RIDS,
    SCENARIO_ORDER,
    SID_RDBI,
    SID_ROUTINE,
    STEP_MS,
    T_ACK_MS,
    T_CONFIRM_MS,
    T_RA_MS,
    TCU_LA,
    TESTER_LA,
    TOTAL_MS,
    TOTAL_STEPS,
    WINDOW_END_STEP,
    WINDOW_START_STEP,
    DiagMonitor,
    Segment,
    SplitMix64,
    classify_epoch,
    pick_identity,
    seed_for,
    wilson_interval_pct,
)

TARGET_KEYS = [s.key for s in M.SCENARIOS if not s.limitation]
LIMITATION_KEYS = [s.key for s in M.SCENARIOS if s.limitation]

RA_STEPS: list[tuple[int, tuple[str, int, int]]] = [(1, M._ra_req())]
RDBI_STEPS: list[tuple[int, tuple[str, int, int]]] = [
    (1, M._ra_req()),
    (4, M._diag_rdbi(ECM_LA)),
]
ROUTINE_STEPS: list[tuple[int, tuple[str, int, int]]] = [
    (1, M._ra_req()),
    (4, M._diag_routine(ECM_LA)),
]
CONFIRM_STEPS: list[tuple[int, tuple[str, int, int]]] = [
    (1, M._ra_req_confirm()),
    (3, M._ra_confirm()),
]


def _probe(
    steps: list[tuple[int, tuple[str, int, int]]],
    faults: tuple[str, ...] = (),
    until: int | None = None,
) -> tuple[str, str]:
    return M._probe_run(steps, faults=faults, until=until)


def _seg(
    steps: list[tuple[int, tuple[str, int, int]]],
    faults: tuple[str, ...] = (),
    until: int = 8,
) -> Segment:
    seg = Segment(M.PROBE_IDENTITY)
    seg.faults = frozenset(faults)
    by_step = {s: op for s, op in steps}
    for k in range(until + 1):
        seg.step(by_step.get(k, M._IDLE), k)
    return seg


def _monitor_run(
    steps: list[tuple[int, tuple[str, int, int]]],
    faults: tuple[str, ...],
    until: int,
) -> DiagMonitor:
    ref = Segment(M.PROBE_IDENTITY)
    flt = Segment(M.PROBE_IDENTITY)
    flt.faults = frozenset(faults)
    mon = DiagMonitor()
    by_step = {s: op for s, op in steps}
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
    assert SplitMix64(BASE_SEED).next_u64() == 0x259102136B9C990E


def test_splitmix_deterministic() -> None:
    a = SplitMix64(12345)
    b = SplitMix64(12345)
    assert [a.next_u64() for _ in range(5)] == [b.next_u64() for _ in range(5)]


def test_seed_for_vectors() -> None:
    assert f"{seed_for(BASE_SEED, 0):016X}" == "CC1E0593558B5EDB"
    assert f"{seed_for(BASE_SEED, 1):016X}" == "A3775B91AC1FB1C4"


def test_seed_for_distinct() -> None:
    values = {seed_for(BASE_SEED, salt) for salt in range(200)}
    assert len(values) == 200


def test_pick_identity_shape() -> None:
    ident = pick_identity(1234)
    assert ident.did in DIDS
    assert ident.rid in RIDS
    assert 0 <= ident.did_value <= 0xFFFF
    assert 0 <= ident.routine_result <= 0xFFFF
    assert set(ident.as_dict()) == {
        "did",
        "did_value",
        "rid",
        "routine_result",
    }


def test_pick_identity_vectors() -> None:
    base = pick_identity(BASE_SEED).as_dict()
    assert base == {
        "did": "F189",
        "did_value": "5307",
        "rid": "FF00",
        "routine_result": "01C2",
    }
    trace = pick_identity(10286304461006761716).as_dict()
    assert trace == {
        "did": "F190",
        "did_value": "35B5",
        "rid": "0202",
        "routine_result": "0F44",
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


# ── 상수 · 시나리오 구성 ─────────────────────────────────────────────────────


def test_module_constants() -> None:
    assert MD.MODULE_NUMBER == 28
    assert MD.EXPERIMENT == "vehicle_sw/doip_diag_p2"
    assert MD.BASE_SEED == BASE_SEED == 20261251
    assert MD.DEFAULT_TRIALS == DEFAULT_TRIALS == 200
    assert STEP_MS == 100
    assert PHASE_STEPS == 36
    assert NUM_PHASES == 17
    assert TOTAL_STEPS == 612
    assert TOTAL_MS == 61200
    assert (WINDOW_START_STEP, WINDOW_END_STEP) == (7, 29)
    assert ANOMALY_LATCH_MS == 300
    assert (T_RA_MS, T_CONFIRM_MS, T_ACK_MS) == (300, 500, 100)
    assert (P2_MS, P2STAR_MS, PENDING_MAX) == (200, 1500, 5)


def test_title_shape() -> None:
    assert MD.TITLE.startswith("차량 SW QA #28: ")
    assert 35 <= len(MD.TITLE) <= 45
    assert "[" not in MD.TITLE and "]" not in MD.TITLE
    for banned in ("TEO", "피클", "블루밍", "비서실", "면접", "포트폴리오"):
        assert banned not in MD.TITLE


def test_scenario_order_shape() -> None:
    assert len(SCENARIO_ORDER) == 17
    assert len(set(SCENARIO_ORDER)) == 17
    assert SCENARIO_ORDER[0] == "ra_gateway_silent"
    assert SCENARIO_ORDER[-1] == LIMITATION_KEY


def test_domain_order_covers_fault_domains() -> None:
    assert DOMAIN_ORDER == ("RA", "ACK", "ROUTE", "P2", "P2STAR")
    assert set(FAULT_DOMAINS.values()) == set(DOMAIN_ORDER)
    assert len(FAULT_DOMAINS) == 16
    assert set(FAULT_SWITCHES) == set(SCENARIO_ORDER)
    assert LIMITATION_KEY not in FAULT_DOMAINS


def test_op_kinds() -> None:
    assert set(OP_KINDS) == {
        "RESET",
        "RA_REQ",
        "RA_REQ_CONFIRM",
        "RA_CONFIRM",
        "DIAG_RDBI",
        "DIAG_ROUTINE",
        "IDLE",
    }


def test_addresses_and_codes() -> None:
    assert (TESTER_LA, GATEWAY_LA) == (0x0E80, 0xE000)
    assert (ECM_LA, TCU_LA, BCM_LA) == (0x0100, 0x0200, 0x0300)
    assert NODE_NAME_BY_LA[ECM_LA] == "ECM"
    assert 0x0999 not in NODE_NAME_BY_LA
    assert (RA_CODE_SUCCESS, RA_CODE_CONFIRM) == (0x10, 0x11)
    assert RA_CODE_UNSUPPORTED_TYPE == 0x06
    assert (NACK_INVALID_SA, NACK_UNKNOWN_TARGET) == (0x02, 0x03)
    assert (SID_RDBI, SID_ROUTINE, NRC_RESPONSE_PENDING) == (0x22, 0x31, 0x78)
    assert "합성 DID 풀" in DID_POOL_NOTE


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
        assert sum(1 for s in chunk if s.op[0] != OP_IDLE) in (3, 4, 5)


def test_timeline_offsets_contiguous() -> None:
    for phase_index, _key in enumerate(SCENARIO_ORDER):
        chunk = M.STEPS[phase_index * PHASE_STEPS :]
        chunk = chunk[:PHASE_STEPS]
        assert [s.offset for s in chunk] == list(range(PHASE_STEPS))
        assert chunk[0].t_ms == phase_index * PHASE_STEPS * STEP_MS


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


def test_phase_scripts_use_window_start() -> None:
    for key in SCENARIO_ORDER:
        script = M.PHASE_SCRIPTS[key]
        assert len(script) == PHASE_STEPS
        assert script[WINDOW_START_STEP][0] != OP_IDLE
        assert script[WINDOW_END_STEP][0] == "RESET"


# ── 모델 — 라우팅 활성화 ─────────────────────────────────────────────────────


def test_ra_default_ok() -> None:
    obs, st = _probe(RA_STEPS, until=3)
    assert obs == ("@1 RA_REQ T>G type=00 ; @2 RA_RSP G>T code=10 tla=0E80 ela=E000")
    assert st == "ra=ACTIVE route=1 res=ra_ok pend=-"


def test_ra_central_first_stage() -> None:
    obs, st = _probe([(1, M._ra_req_confirm())], until=3)
    assert "@2 RA_RSP G>T code=11 tla=0E80 ela=E000" in obs
    assert st == "ra=CONFIRM_WAIT route=0 res=none pend=-"


def test_ra_central_two_step_ok() -> None:
    obs, st = _probe(CONFIRM_STEPS, until=5)
    assert "@3 RA_REQ T>G type=E0 confirm" in obs
    assert "@4 RA_RSP G>T code=10 tla=0E80 ela=E000" in obs
    assert st == "ra=ACTIVE route=1 res=ra_ok pend=-"


def test_ra_silent_timeout() -> None:
    obs, st = _probe(RA_STEPS, faults=("ra_gateway_silent",), until=6)
    assert "@4 TMO RA" in obs
    assert "RA_RSP" not in obs
    assert st == "ra=FAILED route=0 res=ra_tmo pend=-"


def test_ra_wrong_response_code() -> None:
    obs, st = _probe(RA_STEPS, faults=("ra_wrong_response_code",), until=3)
    assert "@2 RA_RSP G>T code=06 tla=0E80 ela=E000" in obs
    assert "@2 V RA_CODE code=06" in obs
    assert st == "ra=FAILED route=0 res=ra_code pend=-"


def test_ra_wrong_tester_la() -> None:
    obs, st = _probe(RA_STEPS, faults=("ra_wrong_tester_la",), until=3)
    assert "@2 RA_RSP G>T code=10 tla=0E81 ela=E000" in obs
    assert "@2 V RA_TLA tla=0E81" in obs
    assert st == "ra=FAILED route=0 res=ra_tla pend=-"


def test_ra_confirmation_loop() -> None:
    obs, st = _probe(CONFIRM_STEPS, faults=("ra_confirmation_loop",), until=5)
    assert obs.count("code=11") == 2
    assert "@4 RA_ABORT reason=confirm_loop" in obs
    assert st == "ra=FAILED route=0 res=ra_confirm_loop pend=-"


def test_ra_timeout_boundary_accepts_response_at_deadline() -> None:
    seg = Segment(M.PROBE_IDENTITY)
    by_step = {1: M._ra_req()}
    for k in range(6):
        seg.step(by_step.get(k, M._IDLE), k)
    assert seg.route_active is True
    assert "TMO RA" not in seg.outputs


def test_ra_reset_clears_route() -> None:
    seg = _seg(RA_STEPS, until=2)
    assert seg.route_active is True
    seg.step(M._RESET, 3)
    assert seg.route_active is False
    assert seg.ra_state == "IDLE"
    assert seg.pending is None


# ── 모델 — 진단 메시지 라우팅 · ACK/NACK ─────────────────────────────────────


def test_diag_before_activation_nack_02() -> None:
    obs, st = _probe([(1, M._diag_rdbi(ECM_LA))], until=4)
    assert "@2 NACK G>T code=02 tgt=ECM" in obs
    assert "@2 V NACK code=02" in obs
    assert st == "ra=IDLE route=0 res=nack pend=-"


def test_diag_unknown_target_nack_03() -> None:
    obs, st = _probe([(1, M._ra_req()), (4, M._diag_rdbi(0x0999))], until=7)
    assert "@5 NACK G>T code=03 tgt=0999" in obs
    assert "@5 V NACK code=03" in obs
    assert st == "ra=ACTIVE route=1 res=nack pend=-"


def test_rdbi_ok_exact_timing() -> None:
    obs, st = _probe(RDBI_STEPS, until=8)
    assert "@4 DIAG T>ECM data=22F189" in obs
    assert "@5 ACK G>T code=00 tgt=ECM" in obs
    assert "@5 FWD G>ECM data=22F189" in obs
    assert "@6 DIAG ECM>T data=62F1895307" in obs
    assert "@6 DONE OK tgt=ECM sid=62" in obs
    assert "TMO P2" not in obs
    assert st == "ra=ACTIVE route=1 res=ok pend=-"


def test_routine_pending_then_final_within_p2star() -> None:
    obs, st = _probe(ROUTINE_STEPS, until=11)
    assert "@4 DIAG T>ECM data=3101FF00" in obs
    assert "@6 DIAG ECM>T data=7F3178" in obs
    assert "@6 PEND tgt=ECM cnt=1" in obs
    assert "@9 DIAG ECM>T data=7101FF0001C2" in obs
    assert "@9 DONE OK tgt=ECM sid=71" in obs
    assert "TMO P2STAR" not in obs
    assert st == "ra=ACTIVE route=1 res=ok pend=-"


def test_ack_missing_probe() -> None:
    obs, st = _probe(RDBI_STEPS, faults=("ack_missing",), until=8)
    assert "@5 FWD G>ECM data=22F189" in obs
    assert "@5 V ACK_TMO" in obs
    assert "ACK G>T" not in obs
    assert "@6 DONE OK tgt=ECM sid=62" in obs
    assert st == "ra=ACTIVE route=1 res=ok pend=-"


def test_ack_wrong_code_probe() -> None:
    obs, _st = _probe(RDBI_STEPS, faults=("ack_wrong_code",), until=8)
    assert "@5 ACK G>T code=10 tgt=ECM" in obs
    assert "@5 V ACK_CODE code=10" in obs
    assert "@6 DONE OK tgt=ECM sid=62" in obs


def test_nack_for_valid_target_probe() -> None:
    obs, st = _probe(RDBI_STEPS, faults=("nack_for_valid_target",), until=8)
    assert "@5 NACK G>T code=03 tgt=ECM" in obs
    assert "@5 V NACK code=03" in obs
    assert "FWD" not in obs
    assert "DIAG ECM>T" not in obs
    assert st == "ra=ACTIVE route=1 res=nack pend=-"


def test_forward_wrong_target_probe() -> None:
    obs, st = _probe(RDBI_STEPS, faults=("forward_wrong_target",), until=8)
    assert "@5 FWD G>TCU data=22F189" in obs
    assert "@6 DIAG TCU>T data=62F1895307" in obs
    assert "@6 V RESP_SRC got=TCU want=ECM" in obs
    assert st == "ra=ACTIVE route=1 res=resp_src pend=-"


def test_response_wrong_source_probe() -> None:
    obs, st = _probe(RDBI_STEPS, faults=("response_wrong_source",), until=8)
    assert "@5 FWD G>ECM data=22F189" in obs
    assert "@6 DIAG BCM>T data=62F1895307" in obs
    assert "@6 V RESP_SRC got=BCM want=ECM" in obs
    assert st == "ra=ACTIVE route=1 res=resp_src pend=-"


def test_response_misrouted_tester_probe() -> None:
    obs, st = _probe(RDBI_STEPS, faults=("response_misrouted_tester",), until=8)
    assert "@6 DIAG ECM>0E81 data=62F1895307" in obs
    assert "@6 TMO P2 tgt=ECM" in obs
    assert "DIAG ECM>T" not in obs
    assert st == "ra=ACTIVE route=1 res=tmo_p2 pend=-"


def test_response_missing_probe() -> None:
    obs, st = _probe(RDBI_STEPS, faults=("response_missing",), until=10)
    assert "@6 TMO P2 tgt=ECM" in obs
    assert "DIAG ECM>T" not in obs
    assert "DONE OK" not in obs
    assert st == "ra=ACTIVE route=1 res=tmo_p2 pend=-"


def test_response_after_p2_probe() -> None:
    obs, st = _probe(RDBI_STEPS, faults=("response_after_p2",), until=10)
    assert "@6 TMO P2 tgt=ECM" in obs
    assert "@7 DIAG ECM>T data=62F1895307" in obs
    assert "@7 ORPHAN RX tgt=ECM data=62F1895307" in obs
    assert "DONE OK" not in obs
    assert st == "ra=ACTIVE route=1 res=tmo_p2 pend=-"


def test_response_wrong_sid_probe() -> None:
    obs, st = _probe(RDBI_STEPS, faults=("response_wrong_sid",), until=8)
    assert "@6 DIAG ECM>T data=63F1895307" in obs
    assert "@6 V RESP_SID got=63 want=62" in obs
    assert st == "ra=ACTIVE route=1 res=resp_sid pend=-"


def test_pending_no_final_probe() -> None:
    obs, st = _probe(ROUTINE_STEPS, faults=("pending_no_final",), until=23)
    assert "@6 PEND tgt=ECM cnt=1" in obs
    assert "@21 TMO P2STAR tgt=ECM" in obs
    assert "data=7101" not in obs
    assert st == "ra=ACTIVE route=1 res=tmo_p2star pend=-"


def test_pending_final_after_p2star_probe() -> None:
    obs, st = _probe(ROUTINE_STEPS, faults=("pending_final_after_p2star",), until=24)
    assert "@21 TMO P2STAR tgt=ECM" in obs
    assert "@22 DIAG ECM>T data=7101FF0001C2" in obs
    assert "@22 ORPHAN RX tgt=ECM data=7101FF0001C2" in obs
    assert st == "ra=ACTIVE route=1 res=tmo_p2star pend=-"


def test_pending_exceeds_max_probe() -> None:
    obs, st = _probe(ROUTINE_STEPS, faults=("pending_exceeds_max",), until=16)
    assert "@10 PEND tgt=ECM cnt=5" in obs
    assert "@11 DIAG ECM>T data=7F3178" in obs
    assert "@11 V PEND_OVER cnt=6" in obs
    assert "@14 ORPHAN RX tgt=ECM data=7101FF0001C2" in obs
    assert st == "ra=ACTIVE route=1 res=pend_over pend=-"


def test_p2star_restarts_on_each_0x78() -> None:
    seg = _seg(ROUTINE_STEPS, faults=("pending_exceeds_max",), until=16)
    assert seg.counters["neg_78"] == 6
    assert seg.counters["pend_over"] == 1
    assert seg.counters["orphans"] == 1
    assert seg.counters["done_ok"] == 0


def test_limit_counter_without_output_change() -> None:
    plain = _seg(RDBI_STEPS, until=6)
    limited = _seg(RDBI_STEPS, faults=(LIMITATION_KEY,), until=6)
    assert plain.outputs == [
        "DIAG ECM>T data=62F1895307",
        "DONE OK tgt=ECM sid=62",
    ]
    assert plain.counters["internal_queue_samples"] == 0
    assert limited.counters["internal_queue_samples"] == 4
    assert limited.state_key() == plain.state_key()
    assert limited.outputs == plain.outputs


def test_no_fault_counters_baseline() -> None:
    seg = _seg(RDBI_STEPS, until=8)
    assert seg.counters["ra_requests"] == 1
    assert seg.counters["ra_active"] == 1
    assert seg.counters["diag_requests"] == 1
    assert seg.counters["acks"] == 1
    assert seg.counters["forwards"] == 1
    assert seg.counters["diag_responses"] == 1
    assert seg.counters["done_ok"] == 1
    assert seg.counters["orphans"] == 0
    assert seg.counters["tmo_p2"] == 0


# ── 감독관 · 사유 분류 ───────────────────────────────────────────────────────


FAULT_CASES: list[tuple[str, int]] = [
    ("ra_gateway_silent", 6),
    ("ra_wrong_response_code", 3),
    ("ra_wrong_tester_la", 3),
    ("ra_confirmation_loop", 5),
    ("ack_missing", 8),
    ("ack_wrong_code", 8),
    ("nack_for_valid_target", 8),
    ("forward_wrong_target", 8),
    ("response_wrong_source", 8),
    ("response_misrouted_tester", 8),
    ("response_missing", 10),
    ("response_after_p2", 10),
    ("response_wrong_sid", 8),
    ("pending_no_final", 24),
    ("pending_final_after_p2star", 25),
    ("pending_exceeds_max", 16),
]


def _steps_for(fault: str) -> list[tuple[int, tuple[str, int, int]]]:
    if fault in ("ra_gateway_silent", "ra_wrong_response_code", "ra_wrong_tester_la"):
        return RA_STEPS
    if fault == "ra_confirmation_loop":
        return CONFIRM_STEPS
    if fault.startswith("pending_"):
        return ROUTINE_STEPS
    return RDBI_STEPS


@pytest.mark.parametrize(("fault", "until"), FAULT_CASES)
def test_classify_each_fault(fault: str, until: int) -> None:
    mon = _monitor_run(_steps_for(fault), (fault,), until)
    assert sorted(mon.fault_counts) == [fault]
    assert mon.fault_times[fault] == mon.first_mismatch_t
    assert mon.epoch_count == 1


def test_classify_no_fault_no_epoch() -> None:
    mon = _monitor_run(RDBI_STEPS, (), 8)
    assert mon.fault_counts == {}
    assert mon.epoch_count == 0
    assert mon.first_mismatch_t is None


def test_classify_limit_no_epoch() -> None:
    mon = _monitor_run(RDBI_STEPS, (LIMITATION_KEY,), 8)
    assert mon.fault_counts == {}
    assert mon.epoch_count == 0


def test_classify_only_when_epoch_closes() -> None:
    ref = Segment(M.PROBE_IDENTITY)
    flt = Segment(M.PROBE_IDENTITY)
    flt.faults = frozenset({"response_missing"})
    mon = DiagMonitor()
    by_step = {s: op for s, op in RDBI_STEPS}
    ctx = "DIAG_RDBI tgt=ECM"
    for k in range(8):
        op = by_step.get(k, M._IDLE)
        ref.step(op, k)
        flt.step(op, k)
        events = mon.checkpoint(
            k * STEP_MS,
            ctx,
            ref_view=ref.view(),
            flt_view=flt.view(),
        )
        assert events == []
    assert mon.epoch_open is True
    assert mon.first_mismatch_t == 600
    assert mon.last_mismatch_t == 700
    closed = mon.finalize(800)
    assert closed == [
        (600, "response_missing"),
        (700, "response_missing"),
    ]
    assert mon.fault_counts == {"response_missing": 2}


def test_classify_unknown_fallback() -> None:
    rows: list[MD.EpochRow] = [(100, ("X",), ("Y",))]
    assert classify_epoch("IDLE", rows) == "unclassified_mismatch"


def test_classify_empty_rows() -> None:
    assert classify_epoch("IDLE", []) is None


def test_monitor_active_domains() -> None:
    mon = _monitor_run(RDBI_STEPS, ("ack_missing",), 8)
    assert mon.active_domains() == ("ACK",)
    assert mon.fault_counts == {"ack_missing": 1}
    assert mon.closed_times == [600]


def test_monitor_no_event_when_equal() -> None:
    mon = DiagMonitor()
    view = _seg(RA_STEPS, until=2).view()
    assert mon.checkpoint(100, "IDLE", ref_view=view, flt_view=view) == []
    assert mon.fault_log == []
    assert mon.checkpoints == 1


def test_monitor_closed_times() -> None:
    mon = _monitor_run(RDBI_STEPS, ("response_missing",), 10)
    assert mon.closed_times == [1000]
    assert mon.fault_counts == {"response_missing": 5}
    assert mon.epoch_open is False
    early = _monitor_run(RDBI_STEPS, (), 10)
    assert early.closed_times == []


def test_format_view_and_probe() -> None:
    seg = _seg(RA_STEPS, until=2)
    assert MD.format_probe(seg.view()) == ("RA_RSP G>T code=10 tla=0E80 ela=E000")
    assert "ra=ACTIVE route=1 res=ra_ok" in MD.format_view(seg.view())
    empty = Segment(M.PROBE_IDENTITY)
    assert MD.format_probe(empty.view()) == "-"


# ── 시뮬레이션 — 정상 3갈래 ──────────────────────────────────────────────────


def test_schedule_ops_and_idle_counts(run: dict[str, Any]) -> None:
    usage = run["vectors"]["policy"]["schedule"]
    assert usage["op_steps"] == 65
    assert usage["idle_steps"] == 547
    assert usage["op_steps"] + usage["idle_steps"] == TOTAL_STEPS


def test_normal_suite_summary(run: dict[str, Any]) -> None:
    n = run["normal"]
    assert n["trials"] == 600
    assert n["false_alarms"] == 0
    assert n["false_positive_rate_pct"] == 0.0
    assert n["wilson95_upper_pct"] == 0.6362
    assert n["ops_total"] == 26000
    assert n["checkpoints_total"] == 244800
    assert n["event_count_total"] == 0


@pytest.mark.parametrize(
    ("family", "ops", "checkpoints", "ops_per_trial"),
    [
        ("normal_full_flow", 13000, 122400, 65),
        ("normal_routing_flow", 2600, 28800, 13),
        ("normal_diag_flow", 10400, 93600, 52),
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
    assert c["ra_requests"] == 7200
    assert c["ra_responses"] == 7200
    assert c["ra_active"] == 6800
    assert c["ra_fail"] == 0
    assert c["diag_requests"] == 5200
    assert c["acks"] == 5200
    assert c["forwards"] == 5200
    assert c["diag_responses"] == 6400
    assert c["neg_78"] == 1200
    assert c["done_ok"] == 5200
    assert c["resets"] == 13600
    assert c["internal_queue_samples"] == 0
    for key in (
        "orphans",
        "nacks",
        "tmo_ra",
        "tmo_ack",
        "tmo_p2",
        "tmo_p2star",
        "pend_over",
    ):
        assert c[key] == 0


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
        ("ra_gateway_silent", 800, 3100, 4200),
        ("ra_wrong_response_code", 4400, 6700, 4200),
        ("ra_wrong_tester_la", 8000, 10300, 4200),
        ("ra_confirmation_loop", 11800, 13900, 3800),
        ("ack_missing", 15200, 15500, 200),
        ("ack_wrong_code", 18800, 19100, 200),
        ("nack_for_valid_target", 22400, 24700, 4200),
        ("forward_wrong_target", 26000, 28300, 4200),
        ("response_wrong_source", 29700, 31900, 4000),
        ("response_misrouted_tester", 33300, 35500, 4000),
        ("response_missing", 36900, 39100, 4000),
        ("response_after_p2", 40500, 42700, 4000),
        ("response_wrong_sid", 44100, 46300, 4000),
        ("pending_no_final", 48000, 49900, 3400),
        ("pending_final_after_p2star", 51600, 53500, 3400),
        ("pending_exceeds_max", 55000, 57100, 3800),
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
        ("ra_gateway_silent", 100),
        ("ra_wrong_response_code", 100),
        ("ra_wrong_tester_la", 100),
        ("ra_confirmation_loop", 300),
        ("ack_missing", 100),
        ("ack_wrong_code", 100),
        ("nack_for_valid_target", 100),
        ("forward_wrong_target", 100),
        ("response_wrong_source", 200),
        ("response_misrouted_tester", 200),
        ("response_missing", 200),
        ("response_after_p2", 200),
        ("response_wrong_sid", 200),
        ("pending_no_final", 500),
        ("pending_final_after_p2star", 500),
        ("pending_exceeds_max", 300),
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
    assert s["internal_queue_samples_flt"] == 800
    assert s["fault_counts_total"] == {}
    assert s["counters_ref"]["internal_queue_samples"] == 0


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
    assert t["fault_events"] == 55800
    assert t["ops"] == 221000
    assert t["checkpoints"] == 2080800
    assert t["internal_queue_samples_flt"] == 800


def test_totals_counters(run: dict[str, Any]) -> None:
    ref = run["totals"]["counters_ref"]
    flt = run["totals"]["counters_flt"]
    assert ref["ra_requests"] == 61200
    assert flt["ra_requests"] == 61200
    assert ref["ra_responses"] == 61200
    assert flt["ra_responses"] == 61000
    assert ref["ra_active"] == 57800
    assert flt["ra_active"] == 57000
    assert ref["ra_fail"] == 0
    assert flt["ra_fail"] == 800
    assert ref["diag_requests"] == 44200
    assert flt["diag_requests"] == 44200
    assert ref["acks"] == 44200
    assert flt["acks"] == 43800
    assert flt["ack_bad"] == 200
    assert ref["nacks"] == 0
    assert flt["nacks"] == 200
    assert ref["forwards"] == 44200
    assert flt["forwards"] == 44000
    assert ref["diag_responses"] == 54400
    assert flt["diag_responses"] == 54600
    assert ref["neg_78"] == 10200
    assert flt["neg_78"] == 11200
    assert ref["done_ok"] == 44200
    assert flt["done_ok"] == 42200
    assert ref["orphans"] == 0
    assert flt["orphans"] == 600
    assert ref["pend_over"] == 0
    assert flt["pend_over"] == 200
    assert ref["resp_src"] == 0
    assert flt["resp_src"] == 400
    assert ref["resp_sid"] == 0
    assert flt["resp_sid"] == 200
    assert ref["tmo_ra"] == 0
    assert flt["tmo_ra"] == 200
    assert ref["tmo_ack"] == 0
    assert flt["tmo_ack"] == 200
    assert ref["tmo_p2"] == 0
    assert flt["tmo_p2"] == 600
    assert ref["tmo_p2star"] == 0
    assert flt["tmo_p2star"] == 400
    assert ref["internal_queue_samples"] == 0
    assert flt["internal_queue_samples"] == 800
    assert ref["resets"] == flt["resets"] == 115600


def test_probe_vectors_regenerated(run: dict[str, Any]) -> None:
    probes = run["vectors"]["probe_vectors"]
    assert len(probes) == 25
    assert M.build_probe_vectors() == probes
    by_name = {row["name"]: row["detail"] for row in probes}
    assert by_name["empty_view"] == ("- || ra=IDLE route=0 res=none pend=-")
    assert by_name["rdbi_ok"].startswith(
        "@1 RA_REQ T>G type=00 ; @2 RA_RSP G>T code=10 tla=0E80 ela=E000"
    )
    assert "@6 DONE OK tgt=ECM sid=62" in by_name["rdbi_ok"]
    assert "@9 DONE OK tgt=ECM sid=71" in by_name["routine_ok"]
    assert "@21 TMO P2STAR tgt=ECM" in by_name["fault_pending_final_after_p2star"]
    assert by_name["fault_limit_queue_depth"] == by_name["rdbi_ok"]


def test_trace_summary(run: dict[str, Any]) -> None:
    trace = run["vectors"]["trace"]
    assert trace["scenario"] == "pending_final_after_p2star"
    assert trace["steps"] == 612
    assert trace["event_count"] == 17
    assert trace["fault_events"] == {"pending_final_after_p2star": 17}
    assert trace["kinds"] == {"fault": 17, "phase": 17, "step": 612}
    assert trace["first_event_time_ms"] == 51600
    assert trace["last_event_time_ms"] == 53200
    assert trace["recovery_time_ms"] == 53500
    assert trace["recovery_latency_ms"] == 300
    assert trace["state_digest_end"] == "28f516324f19533e"
    assert trace["first_phase"] == "ra_gateway_silent"


def test_replay_digest_match(run: dict[str, Any]) -> None:
    rep = run["vectors"]["replay"]
    assert rep["match"] is True
    assert rep["digest_a"] == rep["digest_b"] == "28f516324f19533e"
    assert rep["scenario"] == "pending_final_after_p2star"
    assert rep["seed"] == 10286304461006761716


def test_distinct_digests_per_scenario(run: dict[str, Any]) -> None:
    digests = {run["scenarios"][key]["state_digest_end"] for key in SCENARIO_ORDER}
    assert len(digests) == 17


def test_same_seed_replay_timeline() -> None:
    spec = M.SCENARIO_BY_KEY[M.TRACE_SCENARIO]
    a = M._run_timeline(
        10286304461006761716,
        faults=frozenset({spec.switch}),
        f_start=spec.fault_start_ms,
        f_end=spec.fault_end_ms,
    )
    b = M._run_timeline(
        10286304461006761716,
        faults=frozenset({spec.switch}),
        f_start=spec.fault_start_ms,
        f_end=spec.fault_end_ms,
    )
    assert a["state_digest_end"] == b["state_digest_end"]
    assert a["event_count"] == b["event_count"] == 17
    assert a["first_event_time_ms"] == 51600
    assert a["recovered"] is True


def test_run_without_faults_is_clean() -> None:
    raw = M._run_timeline(12345, faults=EMPTY_FAULTS, phases=M.ALL_PHASES)
    assert raw["event_count"] == 0
    assert raw["state_converged_end"] is True
    assert raw["recovered"] is True
    assert raw["first_event_time_ms"] is None
    assert raw["ops"] == 65
    assert raw["op_counts"][OP_IDLE] == TOTAL_STEPS - 65
    assert raw["checkpoints"] == TOTAL_STEPS


def test_normal_phases_partition() -> None:
    routing = set(M.NORMAL_PHASES["normal_routing_flow"])
    diag = set(M.NORMAL_PHASES["normal_diag_flow"])
    assert routing | diag == set(SCENARIO_ORDER)
    assert routing & diag == set()
    assert len(routing) == 4
    assert len(diag) == 13


# ── 게이트 ───────────────────────────────────────────────────────────────────


def test_gate_all_checks_pass(checks: list[dict[str, Any]]) -> None:
    failed = [c for c in checks if not c["ok"]]
    assert failed == []


def test_gate_check_counts(checks: list[dict[str, Any]]) -> None:
    summary = G._group_summary(checks)
    assert summary["model"]["total"] == 205
    assert summary["normal"]["total"] == 195
    assert summary["scenario"]["total"] == 1904
    assert summary["contract"]["total"] == 1923
    assert summary["replay"]["total"] == 19
    assert len(checks) == 4246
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
    assert "PASS (4246/4246)" in text
    assert "| ecu_queue_depth_unobservable | 0/200 |" in text
