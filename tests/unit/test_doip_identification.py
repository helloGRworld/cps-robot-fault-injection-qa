"""차량 SW QA #27 — DoIP 차량 식별·엔티티 상태 질의 단위 테스트.

모델(엔티티 3대 · 전원 인가 · 차량 안내 3회 · 식별 요청 0x0001~0x0003 ·
엔티티 상태 0x4001/0x4002 · 전원 모드 0x4003/0x4004 · 결함 스위치 17종 ·
감독관), 시뮬레이션(17구간 340스텝 · 정상 3갈래 · 시나리오 16종 + 한계 1종 ·
대조), 게이트(2,250검사)를 확인한다.
"""

from __future__ import annotations

import copy
from typing import Any

import pytest

from experiments.vehicle_sw.doip_identification import doip_id_model as MD
from experiments.vehicle_sw.doip_identification import doip_id_sim as M
from experiments.vehicle_sw.doip_identification import gate_doip27 as G
from experiments.vehicle_sw.doip_identification.doip_id_model import (
    ANNOUNCE_COUNT,
    ANNOUNCE_INTERVAL_MS,
    ANOMALY_LATCH_MS,
    BASE_SEED,
    BODY_LA,
    CHASSIS_LA,
    DEFAULT_TRIALS,
    DOMAIN_ORDER,
    EMPTY_FAULTS,
    FAULT_DOMAINS,
    FAULT_SWITCHES,
    GATEWAY_LA,
    LIMITATION_KEY,
    MAX_DATA_SIZE,
    NODE_ORDER,
    NUM_PHASES,
    OP_IDLE,
    OP_KINDS,
    PHASE_STEPS,
    POWER_NOT_READY,
    POWER_READY,
    SCENARIO_ORDER,
    STEP_MS,
    TOTAL_MS,
    TOTAL_STEPS,
    UDP_SAMPLES_PER_FRAME,
    UNCLASSIFIED_REASON,
    VIN_LENGTH,
    DiscoveryMonitor,
    Segment,
    SplitMix64,
    classify_mismatch,
    format_probe,
    format_view,
    pick_identity,
    seed_for,
    wilson_interval_pct,
)

TARGET_KEYS = [s.key for s in M.SCENARIOS if not s.limitation]
LIMITATION_KEYS = [s.key for s in M.SCENARIOS if s.limitation]


def _seg(
    steps: list[tuple[int, tuple[str, int, int]]],
    faults: tuple[str, ...] = (),
) -> Segment:
    seg = Segment(M.PROBE_IDENTITY)
    seg.faults = frozenset(faults)
    for t_ms, op in steps:
        seg.step(M._resolve_op(op, M.PROBE_IDENTITY), t_ms)
    return seg


def _probe(
    steps: list[tuple[int, tuple[str, int, int]]],
    faults: tuple[str, ...] = (),
) -> str:
    _segment, detail = M._probe_run(steps, faults)
    return detail


def _request(
    request_op: tuple[str, int, int],
    faults: tuple[str, ...] = (),
) -> str:
    return M._probe_request(request_op, faults=faults)


@pytest.fixture(scope="module")
def run() -> dict[str, Any]:
    return M.run_experiment()


@pytest.fixture(scope="module")
def checks(run: dict[str, Any]) -> list[dict[str, Any]]:
    return G.evaluate(run)


# ── 결정론 PRNG · 시드 · 차량 식별자 · Wilson ────────────────────────────────


def test_splitmix_known_vector() -> None:
    assert SplitMix64(0).next_u64() == 0xE220A8397B1DCDAF


def test_splitmix_deterministic() -> None:
    assert SplitMix64(12345).next_u64() == SplitMix64(12345).next_u64()


def test_seed_for_vectors() -> None:
    assert f"{seed_for(BASE_SEED, 0):016X}" == "1460E03BEA56201E"
    assert f"{seed_for(BASE_SEED, 1):016X}" == "C4A671E10AEDA3CA"


def test_seed_for_distinct() -> None:
    seeds = {seed_for(BASE_SEED, i) for i in range(50)}
    assert len(seeds) == 50


def test_pick_identity_shape() -> None:
    ident = pick_identity(BASE_SEED)
    eids = {
        ident.eid_gateway,
        ident.eid_chassis,
        ident.eid_body,
        ident.eid_unknown,
    }
    assert len(ident.vin) == VIN_LENGTH
    assert ident.vin.startswith(MD.VIN_PREFIX)
    assert ident.other_vin != ident.vin
    assert len(ident.other_vin) == VIN_LENGTH
    assert len(eids) == 4
    assert ident.other_gid == ident.gid + 1
    assert ident.gid != ident.other_gid


def test_pick_identity_vectors() -> None:
    base = pick_identity(BASE_SEED).as_dict()
    assert base["vin"] == "KNASY26A057526311"
    assert base["other_vin"] == "KNASY26A057526312"
    assert base["gid"] == "010203040589"
    assert base["eid_gateway"] == "A1B2C3D4E557"
    assert base["eid_unknown"] == "A1B2C3D4E5D7"


def test_pick_identity_deterministic() -> None:
    assert pick_identity(777).as_dict() == pick_identity(777).as_dict()
    assert pick_identity(777).vin != pick_identity(778).vin


@pytest.mark.parametrize(
    ("hits", "total", "expected"),
    [
        (0, 600, [0.0, 0.6362]),
        (0, 200, [0.0, 1.8845]),
        (200, 200, [98.1155, 100.0]),
        (3200, 3200, [99.8801, 100.0]),
        (0, 3200, [0.0, 0.1199]),
    ],
)
def test_wilson_interval(
    hits: int, total: int, expected: list[float]
) -> None:
    assert list(wilson_interval_pct(hits, total)) == expected


# ── 상수 · 타임라인 ──────────────────────────────────────────────────────────


def test_module_constants() -> None:
    assert MD.MODULE_NUMBER == 27
    assert STEP_MS == 100
    assert PHASE_STEPS == 20
    assert NUM_PHASES == 17
    assert TOTAL_STEPS == 340
    assert TOTAL_MS == 34000
    assert ANOMALY_LATCH_MS == 300
    assert ANNOUNCE_COUNT == 3
    assert ANNOUNCE_INTERVAL_MS == 100
    assert UDP_SAMPLES_PER_FRAME == 4
    assert MAX_DATA_SIZE == 4096


def test_title_shape() -> None:
    assert MD.TITLE.startswith("차량 SW QA #27: ")
    assert MD.EXPERIMENT == "vehicle_sw/doip_identification"


def test_scenario_order_shape() -> None:
    assert len(SCENARIO_ORDER) == 17
    assert len(set(SCENARIO_ORDER)) == 17
    assert SCENARIO_ORDER[-1] == LIMITATION_KEY
    assert list(M.SCENARIOS[i].key for i in range(17)) == list(SCENARIO_ORDER)


def test_domain_order_covers_fault_domains() -> None:
    assert set(DOMAIN_ORDER) == set(FAULT_DOMAINS.values())
    assert len(DOMAIN_ORDER) == 6


def test_fault_switches() -> None:
    assert len(FAULT_SWITCHES) == 17
    assert len(FAULT_DOMAINS) == 16
    assert LIMITATION_KEY not in FAULT_DOMAINS


def test_op_kinds() -> None:
    assert len(OP_KINDS) == 9
    assert set(OP_KINDS) == {
        "POWER_ON",
        "SET_POWER",
        "REQ_VID",
        "REQ_VID_EID",
        "REQ_VID_VIN",
        "STATUS_REQ",
        "POWERMODE_REQ",
        "RESET",
        "IDLE",
    }


def test_timeline_shape() -> None:
    assert len(M.STEPS) == TOTAL_STEPS
    assert len({s.phase for s in M.STEPS}) == NUM_PHASES
    assert M.STEPS[0].t_ms == 0
    assert M.STEPS[-1].t_ms == TOTAL_MS - STEP_MS


def test_timeline_phase_boundaries() -> None:
    for idx in range(NUM_PHASES):
        first = M.STEPS[idx * PHASE_STEPS]
        last = M.STEPS[(idx + 1) * PHASE_STEPS - 1]
        assert first.offset == 0
        assert first.op[0] == "RESET"
        assert last.phase == first.phase


def test_scenario_windows() -> None:
    for idx, spec in enumerate(M.SCENARIOS):
        base = idx * PHASE_STEPS * STEP_MS
        assert spec.fault_start_ms == base + 700
        assert spec.fault_end_ms == base + 1500
        assert spec.limitation == (spec.key == LIMITATION_KEY)


def test_limitation_has_no_domain() -> None:
    spec = M.SCENARIO_BY_KEY[LIMITATION_KEY]
    assert spec.domain == "—"
    assert spec.limitation is True
    assert M._expected_domains(spec) == []


# ── 모델 — 전원 인가 · 차량 안내 ─────────────────────────────────────────────


def test_power_on_schedules_announcements() -> None:
    seg = _seg([(0, M._power_on())])
    assert seg.view()[0] == (POWER_READY, POWER_READY, POWER_READY)
    assert seg.view()[1] == ()
    assert seg.states["G"].announce_remaining == 3
    assert seg.states["G"].announce_next_t == 100


def test_announcements_three_slots_then_silent() -> None:
    seg = _seg([
        (0, M._power_on()),
        (100, M._IDLE),
        (200, M._IDLE),
        (300, M._IDLE),
        (400, M._IDLE),
    ])
    assert seg.counters["announcements"] == 9
    assert format_probe(seg.view()) == "-"


def test_announce_order_gateway_chassis_body() -> None:
    seg = _seg([(0, M._power_on()), (100, M._IDLE)])
    nodes = [line.split()[1] for line in seg.view()[1]]
    assert nodes == list(NODE_ORDER)


def test_announce_gateway_far_and_la() -> None:
    seg = _seg([(0, M._power_on()), (100, M._IDLE)])
    lines = seg.view()[1]
    assert "la=E000" in lines[0]
    assert "far=10" in lines[0]
    assert "la=0001" in lines[1]
    assert "far=00" in lines[1]


def test_reset_clears_announcements_and_power() -> None:
    seg = _seg([
        (0, M._power_on()),
        (100, M._IDLE),
        (200, M._RESET),
        (300, M._IDLE),
    ])
    assert seg.view()[0] == (POWER_NOT_READY,) * 3
    assert seg.counters["announcements"] == 3
    assert seg.counters["resets"] == 1


# ── 모델 — 차량 식별 요청 ────────────────────────────────────────────────────


def test_req_vid_requires_ready() -> None:
    seg = _seg([(0, M._req_vid())])
    assert seg.view()[1] == ()
    assert seg.counters["vid_responses"] == 0


def test_req_vid_broadcast_three() -> None:
    seg = _seg([*M._settled(), (400, M._req_vid())])
    assert len(seg.view()[1]) == 3
    assert seg.counters["vid_responses"] == 3


def test_req_vid_eid_filter_gateway_only() -> None:
    seg = _seg([*M._settled(), (400, M._req_vid_eid(0))])
    assert len(seg.view()[1]) == 1
    assert seg.view()[1][0].startswith("VRSP G ")


def test_req_vid_eid_unknown_silent() -> None:
    seg = _seg([*M._settled(), (400, M._req_vid_eid(1))])
    assert seg.view()[1] == ()


def test_req_vid_vin_match_three() -> None:
    seg = _seg([*M._settled(), (400, M._req_vid_vin(0))])
    assert len(seg.view()[1]) == 3
    assert seg.counters["vid_vin_responses"] == 3


def test_req_vid_vin_other_silent() -> None:
    seg = _seg([*M._settled(), (400, M._req_vid_vin(1))])
    assert seg.view()[1] == ()


def test_set_power_not_ready_blocks_vid() -> None:
    seg = _seg([
        *M._settled(),
        (400, M._set_power(CHASSIS_LA, POWER_NOT_READY)),
        (500, M._req_vid()),
    ])
    nodes = [line.split()[1] for line in seg.view()[1]]
    assert nodes == ["G", "B"]
    assert seg.counters["power_off_sets"] == 1


def test_set_power_cancels_pending_announcements() -> None:
    seg = _seg([
        (0, M._power_on()),
        (100, M._set_power(CHASSIS_LA, POWER_NOT_READY)),
        (200, M._IDLE),
        (300, M._IDLE),
    ])
    first = _seg([
        (0, M._power_on()),
        (100, M._set_power(CHASSIS_LA, POWER_NOT_READY)),
    ])
    nodes = [line.split()[1] for line in first.view()[1]]
    assert nodes == ["G", "B"]
    assert seg.counters["announcements"] == 6


# ── 모델 — 엔티티 상태 · 전원 모드 ───────────────────────────────────────────


@pytest.mark.parametrize(
    ("la", "expected"),
    [
        (GATEWAY_LA, "STAT G nt=00 sock=4 data=4096"),
        (CHASSIS_LA, "STAT C nt=01 sock=1 data=4096"),
        (BODY_LA, "STAT B nt=01 sock=1 data=4096"),
    ],
)
def test_status_response(la: int, expected: str) -> None:
    assert _request(M._status_req(la)) == expected


def test_status_unknown_la_silent() -> None:
    seg = _seg([*M._settled(), (400, M._status_req(0x0003))])
    assert seg.view()[1] == ()


def test_powermode_ready() -> None:
    assert _request(M._powermode_req(CHASSIS_LA)) == "PM C mode=01"


def test_powermode_not_ready_after_set() -> None:
    seg = _seg([
        *M._settled(),
        (400, M._set_power(CHASSIS_LA, POWER_NOT_READY)),
        (500, M._powermode_req(CHASSIS_LA)),
    ])
    assert format_probe(seg.view()) == "PM C mode=00"


def test_powermode_before_power_on() -> None:
    assert (
        M._probe_request(M._powermode_req(CHASSIS_LA), powered=False)
        == "PM C mode=00"
    )


# ── 결함 스위치 16종 + 한계 1종 ──────────────────────────────────────────────


def test_fault_announcement_missing() -> None:
    detail = _probe(
        [(0, M._power_on()), (100, M._IDLE)],
        faults=("announcement_missing",),
    )
    assert detail.startswith("ANN C ")
    assert "ANN G " not in detail
    assert "ANN B " in detail


def test_fault_announcement_duplicate() -> None:
    seg = _seg(
        [(0, M._power_on()), (100, M._IDLE)],
        faults=("announcement_duplicate",),
    )
    nodes = [line.split()[1] for line in seg.view()[1]]
    assert nodes == ["G", "G", "C", "B"]
    assert seg.states["G"].announce_remaining == 2


def test_fault_announcement_wrong_vin() -> None:
    detail = _probe(
        [(0, M._power_on()), (100, M._IDLE)],
        faults=("announcement_wrong_vin",),
    )
    ident = M.PROBE_IDENTITY
    assert f"vin=..{ident.other_vin[13:]}" in detail.split(" + ")[0]
    assert f"vin=..{ident.vin[13:]}" in detail.split(" + ")[1]


def test_fault_announcement_wrong_la() -> None:
    detail = _probe(
        [(0, M._power_on()), (100, M._IDLE)],
        faults=("announcement_wrong_la",),
    )
    assert detail.split(" + ")[0].startswith("ANN G la=0001 ")


def test_fault_announcement_wrong_eid() -> None:
    detail = _probe(
        [(0, M._power_on()), (100, M._IDLE)],
        faults=("announcement_wrong_eid",),
    )
    ident = M.PROBE_IDENTITY
    assert f"eid=..{ident.eid_chassis % 0x10000:04X}" in detail.split(
        " + "
    )[0]
    assert f"eid=..{ident.eid_gateway % 0x10000:04X}" not in detail.split(
        " + "
    )[0]


def test_fault_announcement_wrong_far() -> None:
    detail = _probe(
        [(0, M._power_on()), (100, M._IDLE)],
        faults=("announcement_wrong_far",),
    )
    assert "far=00" in detail.split(" + ")[0]
    assert "far=10" not in detail.split(" + ")[0]


def test_fault_vid_req_node_silent() -> None:
    detail = _request(M._req_vid(), faults=("vid_req_node_silent",))
    assert "VRSP G " in detail
    assert "VRSP C " not in detail
    assert "VRSP B " in detail


def test_fault_duplicate_vid_response() -> None:
    seg = _seg(
        [*M._settled(), (400, M._req_vid())],
        faults=("duplicate_vid_response",),
    )
    nodes = [line.split()[1] for line in seg.view()[1]]
    assert nodes == ["G", "C", "B", "B"]


def test_fault_vid_response_wrong_gid() -> None:
    detail = _request(M._req_vid(), faults=("vid_response_wrong_gid",))
    ident = M.PROBE_IDENTITY
    assert f"gid=..{ident.other_gid % 0x10000:04X}" in detail.split(
        " + "
    )[1]
    assert detail.split(" + ")[2].count(f"gid=..{ident.gid % 0x10000:04X}") == 1


def test_fault_eid_filter_ignored() -> None:
    detail = _request(
        M._req_vid_eid(0), faults=("eid_filter_ignored",)
    )
    assert detail.count("VRSP ") == 3


def test_fault_eid_unknown_answered() -> None:
    detail = _request(
        M._req_vid_eid(1), faults=("eid_unknown_answered",)
    )
    assert detail.startswith("VRSP C ")


def test_fault_vin_filter_ignored() -> None:
    detail = _request(M._req_vid_vin(1), faults=("vin_filter_ignored",))
    assert detail.startswith("VRSP G ")


def test_fault_entity_status_ignored() -> None:
    assert (
        _request(M._status_req(GATEWAY_LA), faults=("entity_status_ignored",))
        == "-"
    )


def test_fault_entity_status_overreports_sockets() -> None:
    detail = _request(
        M._status_req(GATEWAY_LA),
        faults=("entity_status_overreports_sockets",),
    )
    assert detail == "STAT G nt=00 sock=8 data=4096"


def test_fault_power_mode_always_ready() -> None:
    seg = _seg(
        [
            *M._settled(),
            (400, M._set_power(CHASSIS_LA, POWER_NOT_READY)),
            (500, M._powermode_req(CHASSIS_LA)),
        ],
        faults=("power_mode_always_ready",),
    )
    assert format_probe(seg.view()) == "PM C mode=01"


def test_fault_power_mode_request_ignored() -> None:
    detail = _request(
        M._powermode_req(CHASSIS_LA),
        faults=("power_mode_request_ignored",),
    )
    assert detail == "-"


def test_limitation_accumulates_samples_without_view_change() -> None:
    steps: list[tuple[int, tuple[str, int, int]]] = [
        *M._settled(),
        (400, M._req_vid()),
    ]
    plain = _seg(steps)
    limited = _seg(steps, faults=(LIMITATION_KEY,))
    assert limited.counters["udp_rx_samples"] == UDP_SAMPLES_PER_FRAME * 12
    assert limited.view() == plain.view()
    assert plain.counters["udp_rx_samples"] == 0


# ── 감독관 · 사유 분류 ───────────────────────────────────────────────────────


def test_classify_unknown_fallback() -> None:
    assert (
        classify_mismatch("IDLE", ((1, 1, 1), ()), ((1, 1, 1), ("X",)))
        == UNCLASSIFIED_REASON
    )


@pytest.mark.parametrize(
    ("fault", "ctx_kind"),
    [
        ("announcement_missing", None),
        ("announcement_duplicate", None),
        ("announcement_wrong_vin", None),
        ("announcement_wrong_la", None),
        ("announcement_wrong_eid", None),
        ("announcement_wrong_far", None),
    ],
)
def test_classify_announcement_faults(
    fault: str, ctx_kind: str | None
) -> None:
    plain = _seg([(0, M._power_on()), (100, M._IDLE)])
    faulty = _seg(
        [(0, M._power_on()), (100, M._IDLE)], faults=(fault,)
    )
    assert (
        classify_mismatch(
            "IDLE", plain.view(), faulty.view()
        )
        == fault
    )


@pytest.mark.parametrize(
    ("fault", "request_op"),
    [
        ("vid_req_node_silent", M._req_vid()),
        ("duplicate_vid_response", M._req_vid()),
        ("vid_response_wrong_gid", M._req_vid()),
        ("eid_filter_ignored", M._req_vid_eid(0)),
        ("eid_unknown_answered", M._req_vid_eid(1)),
        ("vin_filter_ignored", M._req_vid_vin(1)),
        ("entity_status_ignored", M._status_req(GATEWAY_LA)),
        ("entity_status_overreports_sockets", M._status_req(GATEWAY_LA)),
        ("power_mode_request_ignored", M._powermode_req(CHASSIS_LA)),
    ],
)
def test_classify_request_faults(
    fault: str, request_op: tuple[str, int, int]
) -> None:
    steps = [*M._settled(), (400, request_op)]
    plain = _seg(steps)
    faulty = _seg(steps, faults=(fault,))
    op = M._resolve_op(request_op, M.PROBE_IDENTITY)
    assert (
        classify_mismatch(
            M._ctx_of(op), plain.view(), faulty.view()
        )
        == fault
    )


def test_classify_power_mode_always_ready() -> None:
    steps = [
        *M._settled(),
        (400, M._set_power(CHASSIS_LA, POWER_NOT_READY)),
        (500, M._powermode_req(CHASSIS_LA)),
    ]
    plain = _seg(steps)
    faulty = _seg(steps, faults=("power_mode_always_ready",))
    op = M._powermode_req(CHASSIS_LA)
    assert (
        classify_mismatch(
            M._ctx_of(op), plain.view(), faulty.view()
        )
        == "power_mode_always_ready"
    )


def test_monitor_latch_clear_time() -> None:
    monitor = DiscoveryMonitor()
    monitor.checkpoint(
        100, "IDLE", ref_view=((1, 1, 1), ()), flt_view=((1, 1, 1), ("X",))
    )
    monitor.checkpoint(200, "IDLE", ref_view=((1, 1, 1), ()), flt_view=((1, 1, 1), ()))
    assert len(monitor.fault_log) == 1
    assert monitor.latched == {}
    assert monitor.latched_cleared_t == 200


def test_monitor_no_event_when_equal() -> None:
    monitor = DiscoveryMonitor()
    monitor.checkpoint(100, "IDLE", ref_view=((0, 0, 0), ()), flt_view=((0, 0, 0), ()))
    assert monitor.fault_log == []
    assert monitor.checkpoints == 1


def test_monitor_active_domains() -> None:
    monitor = DiscoveryMonitor()
    monitor.checkpoint(
        100,
        "IDLE",
        ref_view=((1, 1, 1), ("ANN G far=10",)),
        flt_view=((1, 1, 1), ("ANN G far=00",)),
    )
    assert monitor.active_domains() == ("IDENTITY",)


def test_format_view_and_probe() -> None:
    seg = _seg([(0, M._power_on())])
    assert format_view(seg.view()) == "out[-] power[1,1,1]"
    assert format_probe(seg.view()) == "-"
    stat_seg = _seg([*M._settled(), (400, M._status_req(GATEWAY_LA))])
    assert format_probe(stat_seg.view()) == "STAT G nt=00 sock=4 data=4096"


# ── 시뮬레이션 — 정상 3갈래 ──────────────────────────────────────────────────


def test_schedule_ops_and_idle_counts(run: dict[str, Any]) -> None:
    usage = run["vectors"]["policy"]["schedule"]
    assert usage["op_steps"] == 65
    assert usage["idle_steps"] == 275
    assert usage["op_steps"] + usage["idle_steps"] == TOTAL_STEPS


def test_normal_suite_summary(run: dict[str, Any]) -> None:
    n = run["normal"]
    assert n["trials"] == 600
    assert n["false_alarms"] == 0
    assert n["false_positive_rate_pct"] == 0.0
    assert n["wilson95_upper_pct"] == 0.6362
    assert n["ops_total"] == 26000
    assert n["checkpoints_total"] == 136000
    assert n["event_count_total"] == 0


@pytest.mark.parametrize(
    ("family", "ops", "checkpoints", "ops_per_trial"),
    [
        ("normal_full_flow", 13000, 68000, 65),
        ("normal_discovery_flow", 8600, 48000, 43),
        ("normal_entity_power_flow", 4400, 20000, 22),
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
    assert c["announcements"] == 61200
    assert c["power_ons"] == 20400
    assert c["resets"] == 13600
    assert c["vid_responses"] == 4800
    assert c["vid_eid_responses"] == 400
    assert c["vid_vin_responses"] == 1200
    assert c["status_responses"] == 800
    assert c["pm_responses"] == 800
    assert c["power_off_sets"] == 800
    assert c["udp_rx_samples"] == 0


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
        ("announcement_missing", 800, 1300, 600),
        ("announcement_duplicate", 2800, 3300, 600),
        ("announcement_wrong_vin", 4800, 5300, 600),
        ("announcement_wrong_la", 6800, 7300, 600),
        ("announcement_wrong_eid", 8800, 9300, 600),
        ("announcement_wrong_far", 10800, 11300, 600),
        ("vid_req_node_silent", 12800, 13100, 200),
        ("duplicate_vid_response", 14800, 15100, 200),
        ("vid_response_wrong_gid", 16800, 17100, 200),
        ("eid_filter_ignored", 18800, 19100, 200),
        ("eid_unknown_answered", 20800, 21100, 200),
        ("vin_filter_ignored", 22900, 23200, 200),
        ("entity_status_ignored", 24800, 25100, 200),
        ("entity_status_overreports_sockets", 26800, 27100, 200),
        ("power_mode_always_ready", 28800, 29100, 200),
        ("power_mode_request_ignored", 30800, 31100, 200),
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


def test_scenario_detection_latencies(run: dict[str, Any]) -> None:
    for key in TARGET_KEYS:
        s = run["scenarios"][key]
        expected = 200 if key == "vin_filter_ignored" else 100
        assert s["detection_latency_ms"] == expected
        assert (
            s["first_detection_time_ms"] - s["fault_start_ms"] == expected
        )


def test_limitation_scenario_zero(run: dict[str, Any]) -> None:
    s = run["scenarios"][LIMITATION_KEY]
    assert s["limitation"] is True
    assert s["detected"] == 0
    assert s["event_count_total"] == 0
    assert s["first_detection_time_ms"] is None
    assert s["recovered"] == DEFAULT_TRIALS
    assert s["blast_radius"] == 0
    assert s["udp_samples_flt"] == 2400
    assert s["fault_counts_total"] == {}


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
    assert t["fault_events"] == 5600
    assert t["ops"] == 221000
    assert t["checkpoints"] == 1156000
    assert t["udp_samples_flt"] == 2400


def test_totals_counters(run: dict[str, Any]) -> None:
    ref = run["totals"]["counters_ref"]
    flt = run["totals"]["counters_flt"]
    assert ref["announcements"] == 520200
    assert flt["announcements"] == 520200
    assert ref["vid_responses"] == 40800
    assert flt["vid_responses"] == 40800
    assert ref["vid_eid_responses"] == 3400
    assert flt["vid_eid_responses"] == 4000
    assert ref["vid_vin_responses"] == 10200
    assert flt["vid_vin_responses"] == 10400
    assert ref["status_responses"] == 6800
    assert flt["status_responses"] == 6600
    assert ref["pm_responses"] == 6800
    assert flt["pm_responses"] == 6600
    assert ref["udp_rx_samples"] == 0
    assert flt["udp_rx_samples"] == 2400
    assert ref["power_off_sets"] == flt["power_off_sets"] == 6800


def test_probe_vectors_regenerated(run: dict[str, Any]) -> None:
    probes = run["vectors"]["probe_vectors"]
    assert len(probes) == 34
    assert M.build_probe_vectors() == probes
    by_name = {row["name"]: row["detail"] for row in probes}
    assert by_name["empty_view"] == "-"
    assert by_name["status_gateway"] == "STAT G nt=00 sock=4 data=4096"
    assert by_name["powermode_ready"] == "PM C mode=01"
    assert by_name["fault_power_mode_request_ignored"] == "-"
    assert by_name["fault_entity_status_ignored"] == "-"


def test_trace_summary(run: dict[str, Any]) -> None:
    trace = run["vectors"]["trace"]
    assert trace["scenario"] == "announcement_wrong_vin"
    assert trace["steps"] == 340
    assert trace["event_count"] == 3
    assert trace["fault_events"] == {"announcement_wrong_vin": 3}
    assert trace["kinds"] == {"fault": 3, "phase": 17, "step": 340}
    assert trace["first_event_time_ms"] == 4800
    assert trace["last_event_time_ms"] == 5000
    assert trace["recovery_time_ms"] == 5300
    assert trace["recovery_latency_ms"] == 300
    assert trace["state_digest_end"] == "861a58ec279ff71b"
    assert trace["first_phase"] == "announcement_missing"


def test_replay_digest_match(run: dict[str, Any]) -> None:
    rep = run["vectors"]["replay"]
    assert rep["match"] is True
    assert rep["digest_a"] == rep["digest_b"]
    assert rep["scenario"] == "announcement_wrong_vin"
    assert rep["seed"] == 4465773071225764700


def test_distinct_digests_per_scenario(run: dict[str, Any]) -> None:
    digests = {
        run["scenarios"][key]["state_digest_end"]
        for key in SCENARIO_ORDER
    }
    assert len(digests) == 17


def test_same_seed_replay_timeline() -> None:
    spec = M.SCENARIO_BY_KEY[M.TRACE_SCENARIO]
    a = M._run_timeline(
        4465773071225764700,
        faults=frozenset({spec.switch}),
        f_start=spec.fault_start_ms,
        f_end=spec.fault_end_ms,
    )
    b = M._run_timeline(
        4465773071225764700,
        faults=frozenset({spec.switch}),
        f_start=spec.fault_start_ms,
        f_end=spec.fault_end_ms,
    )
    assert a["state_digest_end"] == b["state_digest_end"]
    assert a["event_count"] == b["event_count"] == 3
    assert a["first_event_time_ms"] == 4800


def test_run_without_faults_is_clean() -> None:
    raw = M._run_timeline(12345, faults=EMPTY_FAULTS, phases=M.ALL_PHASES)
    assert raw["event_count"] == 0
    assert raw["state_converged_end"] is True
    assert raw["ops"] == 65
    assert raw["op_counts"][OP_IDLE] == TOTAL_STEPS - 65
    assert raw["checkpoints"] == TOTAL_STEPS


# ── 게이트 ───────────────────────────────────────────────────────────────────


def test_gate_all_checks_pass(checks: list[dict[str, Any]]) -> None:
    failed = [c for c in checks if not c["ok"]]
    assert failed == []


def test_gate_check_counts(checks: list[dict[str, Any]]) -> None:
    summary = G._group_summary(checks)
    assert summary["model"]["total"] == 191
    assert summary["normal"]["total"] == 35
    assert summary["scenario"]["total"] == 315
    assert summary["contract"]["total"] == 1692
    assert summary["replay"]["total"] == 17
    assert len(checks) == 2250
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
    assert "PASS (2250/2250)" in text
    assert "| udp_multicast_rx_drop_unobservable | 0/200 |" in text
