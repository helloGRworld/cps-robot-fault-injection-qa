"""무선 FW QA #1~#5 (wireless-layer-qa) 시뮬레이터와 게이트의 성질을 고정한다.

다섯 편은 같은 질문을 다른 층에서 묻는다.

  · **#1 4계층(PHY·MAC·Driver·SDK)** — 앱 지표(ping·throughput·도달률)는 PHY·MAC
    열화에서 모두 통과하고, 계층을 나눠 센 카운터만 어느 층이 흔들렸는지 말한다.
  · **#2 해제 순서(Kr00k)** — 제로화가 flush 보다 먼저 나가면 0 키 프레임이 샌다.
    잔여 큐가 0인 참조(E)는 누출이 없지만 순서 기준(G2·G3·G5)은 여전히 빨간불이다.
  · **#3 재키잉 PN·Replay(XRACK)** — 같은 키 재설치(msg3 재전송)에 PN 을 0으로
    되돌리면 nonce 재사용·재생 수용·조용한 블랙아웃 중 하나가 반드시 보인다.
  · **#4 저전력 복귀 GTK** — MIC 실패를 세기만 하면 좀비 상태. ping 은 100 %,
    그룹 트래픽(ARP)만 1.7 % 로 떨어진다.
  · **#5 핸드오버·Beacon Loss** — 판단 파라미터를 바꾼 A·B·C 는 0~1/6, 절차를
    바꾼 D(사전 스캔 + FT)만 6/6.

게이트 규칙은 각 편의 기준(6개)을 `gate.py` 에 모아 두었다. 게이트 빨간불은
회귀가 아니라 이 편이 재현하는 실패 그 자체이고, 참조 변형만 6/6 이어야 한다.
"""

from __future__ import annotations

import importlib

import numpy as np
import pytest

PKG = "experiments.wireless.wireless-layer-qa"


def _mod(name: str):
    return importlib.import_module(f"{PKG}.{name}")


d1 = _mod("day1_layer_faults")
d2 = _mod("day2_disassoc_order")
d3 = _mod("day3_rekey_pn")
d4 = _mod("day4_power_save_gtk")
d5 = _mod("day5_handover_beacon")
wgate = _mod("gate")


def _mean_of(runs: list[dict]) -> dict:
    return {
        "metrics": {
            k: {"mean": float(np.mean([r[k] for r in runs]))}
            for k, v in runs[0].items()
            if isinstance(v, (int, float))
        }
    }


# ───────────────────────────── 공통 픽스처 ─────────────────────────────
@pytest.fixture(scope="module")
def day1_report() -> dict:
    return {sc.name: d1.aggregate(sc) for sc in d1.SCENARIOS}


@pytest.fixture(scope="module")
def day2_report() -> dict:
    return {v.key: d2.aggregate(v) for v in d2.build_variants()}


@pytest.fixture(scope="module")
def day3_report() -> dict:
    return {
        v.key: _mean_of([d3.aggregate(v, s) for s in d3.SEEDS]) for v in d3.VARIANTS
    }


@pytest.fixture(scope="module")
def day4_report() -> dict:
    return {v.key: _mean_of([d4.simulate(v, s) for s in d4.SEEDS]) for v in d4.VARIANTS}


@pytest.fixture(scope="module")
def day5_report() -> dict:
    return {v.key: d5.run_variant(v, d5.SEEDS) for v in d5.VARIANTS}


# ══════════════════════════ #1 4계층 장애 주입 ══════════════════════════
def test_day1_has_one_scenario_per_layer() -> None:
    assert [sc.name for sc in d1.SCENARIOS] == [
        "baseline",
        "phy",
        "mac",
        "driver",
        "sdk",
    ]


def test_day1_same_seed_is_the_same_run() -> None:
    a = d1.run_once(d1.SCENARIOS[2], 102)
    b = d1.run_once(d1.SCENARIOS[2], 102)
    for k in ("delivered", "retried", "timeouts", "p95", "p99", "burst"):
        assert a[k] == b[k]


def test_day1_another_seed_is_another_run() -> None:
    a = d1.run_once(d1.SCENARIOS[2], 101)
    b = d1.run_once(d1.SCENARIOS[2], 102)
    assert a["retried"] != b["retried"]


def test_day1_stall_overlap_counts_only_the_stall_window() -> None:
    # 주기 5 s, 정지 700 ms -> 4,300~5,000 ms 창
    assert d1._stall_overlap(0.0, 10.0, 5.0, 700.0) == 0.0
    assert d1._stall_overlap(4400.0, 4500.0, 5.0, 700.0) == 100.0


def test_day1_baseline_link_is_clean(day1_report: dict) -> None:
    m = day1_report["baseline"]["metrics"]
    assert m["delivery_pct"]["mean"] == pytest.approx(100.0)
    assert m["driver_drop"]["mean"] == 0.0
    assert m["mac_drop"]["mean"] == 0.0
    assert m["burst"]["mean"] == 0.0
    assert m["crc_frames"]["mean"] < 10.0


def test_day1_phy_fault_shows_in_crc_not_in_delivery(day1_report: dict) -> None:
    base = day1_report["baseline"]["metrics"]
    phy = day1_report["phy"]["metrics"]
    assert phy["crc_frames"]["mean"] >= 100.0 * base["crc_frames"]["mean"]
    assert phy["delivery_pct"]["mean"] >= 99.9


def test_day1_mac_fault_raises_retry_and_access_latency(day1_report: dict) -> None:
    base = day1_report["baseline"]["metrics"]
    mac = day1_report["mac"]["metrics"]
    assert mac["retried"]["mean"] > 100.0 * base["retried"]["mean"]
    assert mac["access_p95"]["mean"] > 10.0
    assert mac["delivery_pct"]["mean"] >= 99.5


def test_day1_driver_stall_shows_as_queue_drop_and_burst(day1_report: dict) -> None:
    driver = day1_report["driver"]["metrics"]
    assert driver["driver_drop"]["mean"] > 400.0
    assert driver["burst"]["mean"] >= 50.0
    assert driver["delivery_pct"]["mean"] < 90.0


def test_day1_sdk_stall_shows_as_deadline_misses(day1_report: dict) -> None:
    base = day1_report["baseline"]["metrics"]
    sdk = day1_report["sdk"]["metrics"]
    assert sdk["timeouts"]["mean"] > 0.0
    assert sdk["p99"]["mean"] > 2.0 * base["p99"]["mean"]
    assert sdk["delivery_pct"]["mean"] < 99.5


def test_day1_naive_checks_stay_green_where_the_layer_moved() -> None:
    naive = {sc.name: d1.naive_checks(sc) for sc in d1.SCENARIOS}
    assert naive["baseline"]["passes"] == 3
    assert naive["phy"]["passes"] == 3  # PHY CRC 가 100배 늘어도 세 검사는 통과
    assert naive["mac"]["passes"] == 3  # MAC p95 4배 늘어도 세 검사는 통과
    assert naive["driver"]["telemetry"]["pass"] is False
    assert naive["sdk"]["telemetry"]["pass"] is False


def test_day1_layer_gate_names_the_layer(day1_report: dict) -> None:
    gates = wgate.summarize(wgate.day1_gates(day1_report))
    assert gates["baseline"]["passed"] == 6 and gates["baseline"]["red"] == []
    assert gates["phy"]["passed"] == 5
    assert gates["phy"]["red"] == ["phy_crc_within_10x_normal"]
    assert gates["mac"]["passed"] == 5
    assert gates["mac"]["red"] == ["mac_access_p95_le_10ms"]
    assert gates["driver"]["passed"] == 3
    assert gates["sdk"]["passed"] == 4
    assert gates["sdk"]["red"] == [
        "driver_max_burst_le_2",
        "sdk_deadline_miss_le_0_5pct",
    ]


def test_day1_every_scenario_answers_the_same_six_criteria(day1_report: dict) -> None:
    gates = wgate.day1_gates(day1_report)
    assert all(len(g) == 6 for g in gates.values())


# ══════════════════════════ #2 해제 순서(Kr00k) ══════════════════════════
def _day2_variant(key: str):
    return next(v for v in d2.build_variants() if v.key == key)


def test_day2_variants_cover_order_flush_and_reference() -> None:
    assert [v.key for v in d2.build_variants()] == ["A", "B", "C", "D", "E"]


def test_day2_good_sequence_zeroes_after_dma_and_flush() -> None:
    b = _day2_variant("B")
    assert b.zero > b.dma
    assert b.flush_ack >= b.dma


def test_day2_zeroized_before_flush_leaks_queued_frames() -> None:
    a = _day2_variant("A")
    starts, sent, leak = d2.event_frames(a, 3, 0.0)
    assert len(starts) == 3
    assert len(sent) == 3
    assert len(leak) == 2  # 제로화(0.05 ms) 뒤에 시작하는 2개는 0 키로 나간다


def test_day2_gate_then_dma_then_flush_then_zero_leaks_nothing() -> None:
    b = _day2_variant("B")
    _, _, leak = d2.event_frames(b, 3, 0.0)
    assert leak.size == 0


def test_day2_leak_numbers_follow_the_order(day2_report: dict) -> None:
    m = {k: v["metrics"] for k, v in day2_report.items()}
    assert m["A"]["leak_frames"]["mean"] > 9000.0
    assert m["A"]["leak_event_pct"]["mean"] == pytest.approx(67.5, abs=0.2)
    assert m["B"]["leak_frames"]["mean"] == 0.0
    assert m["C"]["leak_frames"]["mean"] > 100.0  # early ACK 를 DMA 완료로 착각
    assert m["D"]["leak_frames"]["mean"] > 9000.0  # flush 를 워크큐로 미룸
    assert m["E"]["leak_frames"]["mean"] == 0.0  # 잔여 큐 0 참조


def test_day2_workqueue_defer_breaks_reconnect_budget(day2_report: dict) -> None:
    m = {k: v["metrics"] for k, v in day2_report.items()}
    assert m["B"]["reconnect_p95"]["mean"] <= 45.0
    assert m["D"]["reconnect_p95"]["mean"] > 45.0


def test_day2_only_the_good_sequence_is_six_of_six(day2_report: dict) -> None:
    assert day2_report["B"]["gate_pass"] == 6
    assert day2_report["A"]["gate_pass"] == 2
    assert day2_report["C"]["gate_pass"] == 2
    assert day2_report["D"]["gate_pass"] == 0
    assert day2_report["E"]["gate_pass"] == 3


def test_day2_empty_queue_reference_fails_the_order_gates(day2_report: dict) -> None:
    e = day2_report["E"]
    assert e["gates"]["G1 제로키 프레임 0"] is True
    assert e["gates"]["G2 제로화 > 마지막 DMA 완료"] is False
    assert e["gates"]["G3 flush ACK 시점 엔진 idle"] is False
    assert e["gates"]["G5 제로화 ≥ 전송 상한"] is False


def test_day2_wait_for_flush_ack_closes_the_window_at_0_14ms() -> None:
    pairs = [d2.sample_events(s) for s in d2.SEEDS]
    sweep = d2.sweep_flush_wait([p[0] for p in pairs], [p[1] for p in pairs])
    zero_leak = [r["wait_ms"] for r in sweep if r["leak_event_pct"] == 0.0]
    assert min(zero_leak) == pytest.approx(0.14)


def test_day2_depth_curve_grows_with_the_queue() -> None:
    rows = {r["key"]: r["leak"] for r in d2.depth_curve()}
    assert rows["A"][0] == 0.0
    assert all(b >= a for a, b in zip(rows["A"], rows["A"][1:]))
    assert rows["B"] == [0.0] * len(rows["B"])
    assert rows["D"][-1] > rows["A"][-1] or rows["D"][-1] == pytest.approx(
        rows["A"][-1], abs=1.1
    )


# ══════════════════════ #3 재키잉 PN·Replay ══════════════════════
def test_day3_events_repeat_the_same_key_msg3() -> None:
    events = d3.build_events(np.random.default_rng(301))
    assert len(events) == 9
    assert sum(1 for e in events if e.same_key) == 6


def test_day3_no_guard_reuses_nonces_and_accepts_replay(day3_report: dict) -> None:
    a = day3_report["A"]["metrics"]
    assert a["reuse"]["mean"] == pytest.approx(31200.0)
    assert a["replay_accepted"]["mean"] == pytest.approx(300.0)
    assert a["delivery_pct"]["mean"] == pytest.approx(100.0)  # 앱 지표는 정상
    assert a["pn_max"]["mean"] == pytest.approx(6000.0)


def test_day3_rx_counter_reset_only_is_a_replay_hole(day3_report: dict) -> None:
    b = day3_report["B"]["metrics"]
    assert b["reuse"]["mean"] == 0.0
    assert b["replay_accepted"]["mean"] == pytest.approx(300.0)
    assert b["delivery_pct"]["mean"] == pytest.approx(100.0)
    assert b["pn_max"]["mean"] == pytest.approx(60000.0)


def test_day3_tx_pn_reset_only_is_a_silent_blackout(day3_report: dict) -> None:
    c = day3_report["C"]["metrics"]
    assert c["reuse"]["mean"] > 15000.0
    assert c["delivery_pct"]["mean"] == pytest.approx(74.0, abs=0.2)
    assert c["blackout_max_s"]["mean"] == pytest.approx(15.0, abs=0.1)
    assert c["recoveries"]["mean"] > 0.0  # 워치독이 겨우 되살린다
    assert c["replay_accepted"]["mean"] == 0.0


def test_day3_duplicate_msg3_guard_is_clean(day3_report: dict) -> None:
    d = day3_report["D"]["metrics"]
    assert d["reuse"]["mean"] == 0.0
    assert d["replay_accepted"]["mean"] == 0.0
    assert d["delivery_pct"]["mean"] == pytest.approx(100.0)
    assert d["blackout_count"]["mean"] == 0.0
    assert d["pn_max"]["mean"] == pytest.approx(60000.0)


def test_day3_gate_matrix(day3_report: dict) -> None:
    gates = wgate.summarize(wgate.day3_gates(day3_report))
    assert gates["A"]["passed"] == 2
    assert gates["A"]["red"] == [
        "g1_duplicate_msg3_ignored",
        "g2_nonce_reuse_zero",
        "g3_pn_monotonic_after_reinstall",
        "g4_replay_accepted_zero",
    ]
    assert gates["B"]["passed"] == 4
    assert gates["B"]["red"] == ["g1_duplicate_msg3_ignored", "g4_replay_accepted_zero"]
    assert gates["C"]["passed"] == 1
    assert gates["D"]["passed"] == 6 and gates["D"]["red"] == []


def test_day3_same_seed_is_the_same_run() -> None:
    v = d3.VARIANTS[2]
    assert d3.aggregate(v, 303) == d3.aggregate(v, 303)


# ══════════════════════ #4 저전력 복귀 GTK ══════════════════════
def test_day4_window_test() -> None:
    assert d4.in_window(0.0, 512.0, 8.0) is True
    assert d4.in_window(7.9, 512.0, 8.0) is True
    assert d4.in_window(8.0, 512.0, 8.0) is False
    assert d4.in_window(512.0, 512.0, 8.0) is True


def test_day4_zombie_state_keeps_ping_but_loses_group_traffic(
    day4_report: dict,
) -> None:
    a = day4_report["A"]["metrics"]
    assert a["ping_success_pct"]["mean"] == pytest.approx(100.0)
    assert a["arp_success_pct"]["mean"] < 2.0
    assert a["zombie_s"]["mean"] == pytest.approx(3540.0, abs=1.0)
    assert a["miss_pct"]["mean"] > 90.0


def test_day4_all_fixed_variants_see_the_same_gtk_misses(day4_report: dict) -> None:
    awake = {
        k: day4_report[k]["metrics"]["awake_misses"]["mean"] for k in ("A", "B", "C")
    }
    assert awake["A"] == awake["B"] == awake["C"]
    assert day4_report["D"]["metrics"]["misses"]["mean"] == 0.0


def test_day4_arp_reconnect_is_slow_but_passes_g6(day4_report: dict) -> None:
    b = day4_report["B"]["metrics"]
    assert b["zombie_max_s"]["mean"] == pytest.approx(1.2, abs=0.05)
    assert b["arp_success_pct"]["mean"] >= 95.0
    assert b["recovery_ms_p50"]["mean"] == pytest.approx(1200.0)


def test_day4_mic_triggered_gtk_rerequest_recovers_in_40ms(day4_report: dict) -> None:
    c = day4_report["C"]["metrics"]
    assert c["zombie_max_s"]["mean"] == pytest.approx(0.04, abs=0.01)
    assert c["arp_success_pct"]["mean"] > 98.0
    assert c["ping_success_pct"]["mean"] == pytest.approx(100.0)


def test_day4_awake_reference_never_misses(day4_report: dict) -> None:
    d = day4_report["D"]["metrics"]
    assert d["zombie_s"]["mean"] == 0.0
    assert d["arp_success_pct"]["mean"] == pytest.approx(100.0)


def test_day4_gate_matrix(day4_report: dict) -> None:
    gates = wgate.summarize(wgate.day4_gates(day4_report))
    assert gates["A"]["passed"] == 0
    assert gates["B"]["passed"] == 4
    assert gates["B"]["red"] == ["g1_gtk_miss_zero", "g5_recover_without_reconnect"]
    assert gates["C"]["passed"] == 5
    assert gates["C"]["red"] == ["g1_gtk_miss_zero"]
    assert gates["D"]["passed"] == 6 and gates["D"]["red"] == []


def test_day4_longer_sleep_period_hides_more_gtk_rotations() -> None:
    sweep = d4.sweep([128.0, 256.0, 512.0, 1024.0, 2048.0, 4096.0])
    miss = [r["miss_pct"] for r in sweep]
    assert all(b >= a for a, b in zip(miss, miss[1:]))
    assert sweep[0]["awake_pct"] == pytest.approx(6.25)
    assert sweep[-1]["miss_pct"] == pytest.approx(100.0)


# ══════════════════════ #5 핸드오버·Beacon Loss ══════════════════════
def test_day5_walk_path_pauses_at_the_midpoint() -> None:
    assert d5.position(0.0) == pytest.approx(0.0)
    assert d5.position(25.0) == pytest.approx(20.0)
    assert d5.position(30.0) == pytest.approx(20.0)
    assert d5.position(50.0) == pytest.approx(32.0)
    assert d5.position(70.0) == pytest.approx(48.0)


def test_day5_weak_signal_loss_rises_monotonically() -> None:
    loss = [d5.frame_loss(x) for x in (-60.0, -68.0, -70.0, -76.0, -80.0, -84.0, -85.0)]
    assert all(b >= a for a, b in zip(loss, loss[1:]))
    assert d5.frame_loss(-60.0) < 0.01
    assert d5.frame_loss(-85.0) > 0.9


def test_day5_beacon_loss_starts_below_minus_76() -> None:
    assert d5.beacon_loss(-76.0) == 0.0
    assert d5.beacon_loss(-80.0) == pytest.approx(0.375)
    assert d5.beacon_loss(-84.0) == pytest.approx(0.75)
    assert d5.beacon_loss(-85.0) > 0.9


def test_day5_interference_bursts_are_bounded() -> None:
    assert d5.in_interference(12000.0) is True
    assert d5.in_interference(12199.0) is True
    assert d5.in_interference(12200.0) is False


def test_day5_sticky_and_default_roams_arrive_as_a_burst(day5_report: dict) -> None:
    a = day5_report["A"]["metrics"]
    assert a["roam_max_ms"]["mean"] > 150.0
    assert a["burst_mean"]["mean"] > 20.0
    assert a["worst_1s_pct"]["mean"] < 50.0
    b = day5_report["B"]["metrics"]
    assert b["blackout_ms"]["mean"] > 1000.0
    assert b["spurious"]["mean"] > 1.0


def test_day5_ping_pong_roams_most_and_loses_most(day5_report: dict) -> None:
    c = day5_report["C"]["metrics"]
    assert c["roams"]["mean"] > 3.0
    assert c["spurious"]["mean"] > 5.0
    assert c["blackout_ms"]["mean"] > 3000.0
    assert c["beacon_loss_pct"]["mean"] > 6.0


def test_day5_prescan_and_ft_meet_every_budget(day5_report: dict) -> None:
    d = day5_report["D"]["metrics"]
    assert d["roam_max_ms"]["mean"] <= 150.0
    assert d["blackout_ms"]["mean"] <= 200.0
    assert d["burst_mean"]["mean"] <= 3.0
    assert d["spurious"]["mean"] == 0.0
    assert d["worst_1s_pct"]["mean"] >= 70.0


def test_day5_gate_matrix(day5_report: dict) -> None:
    gates = wgate.summarize(wgate.day5_gates(day5_report))
    assert gates["A"]["passed"] == 1
    assert gates["A"]["red"] == [
        "g1_single_blackout_le_150ms",
        "g2_total_blackout_le_200ms",
        "g3_beacon_loss_le_2pct",
        "g4_reconnect_burst_le_3",
        "g6_worst_second_ge_70pct",
    ]
    assert gates["B"]["passed"] == 0
    assert gates["C"]["passed"] == 0
    assert gates["D"]["passed"] == 6 and gates["D"]["red"] == []


def test_day5_same_seed_is_the_same_run() -> None:
    v = d5.VARIANTS[0]
    a = d5.simulate(v, 501)
    b = d5.simulate(v, 501)
    for k in ("roams", "blackout_ms", "burst_mean", "delivery_pct", "beacon_loss_pct"):
        assert a[k] == b[k]


# ══════════════════════════ 게이트 CLI ══════════════════════════
def test_gate_cli_writes_json_and_exits_zero_for_a_reference(tmp_path, capsys) -> None:
    out = tmp_path / "gate.json"
    rc = wgate.main(["--day", "4", "--json", str(out)])
    assert rc == 0
    data = __import__("json").loads(out.read_text())
    assert data["4"]["reference"] == "D"
    assert data["4"]["variants"]["D"]["passed"] == 6
    assert "day4 ref D" in capsys.readouterr().out


def test_gate_rules_cover_five_episodes() -> None:
    assert sorted(wgate.GATE_FUNCS) == [1, 2, 3, 4, 5]
    assert wgate.REFERENCE == {1: "baseline", 2: "B", 3: "D", 4: "D", 5: "D"}
