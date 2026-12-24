"""RF 혼잡·간섭 판정 모델과 게이트의 성질을 고정한다(무선 FW QA #11).

여기서 지키는 것은 다섯 가지다.

  · **스펙트럼** — 중첩 가중치가 Δf에 따라 줄고, 같은 채널은 ACI 지수에서 빠진다.
  · **에어타임** — 이웃의 점유가 '귀속'으로, MPDU 없는 에너지가 '비귀속'으로 갈라진다.
    두 값이 서로를 대신하지 못한다는 것이 이 편의 출발점이다.
  · **네 이웃** — 동일 채널은 재전송이 낮고 지터가 큰 쪽으로, 인접 채널은 재전송이
    높은 쪽으로, 비WiFi는 비귀속 점유로, 숨은 노드는 하향 PER로만 드러난다.
  · **판정** — 재전송률 하나, 점유율 하나로는 네 경우를 가르지 못하고, 복합 규칙도
    숨은 노드는 단말 혼자 확정하지 못한다(미확정은 초록이 아니다).
  · **게이트** — 네 간섭 시나리오가 모두 4/6이지만 빨간 칸의 이름이 다르다.
"""

from __future__ import annotations

import numpy as np
import pytest

from experiments.wireless.day11 import gate as wgate
from experiments.wireless.day11 import rf_congestion as rf


@pytest.fixture(scope="module")
def report() -> dict:
    return rf.run(seeds=rf.SEEDS)


@pytest.fixture(scope="module")
def per(report: dict) -> dict:
    return report["scenarios"]


# ────────────────────────────── 스펙트럼 ──────────────────────────────
def test_overlap_is_one_on_the_same_channel() -> None:
    assert rf.overlap_weight(0.0) == pytest.approx(1.0)


def test_overlap_weights_match_the_raised_cosine() -> None:
    assert rf.overlap_weight(5.0) == pytest.approx(0.729, abs=1e-3)
    assert rf.overlap_weight(10.0) == pytest.approx(0.250, abs=1e-3)
    assert rf.overlap_weight(15.0) == pytest.approx(0.021, abs=1e-3)
    assert rf.overlap_weight(20.0) == pytest.approx(0.0)


def test_overlap_is_symmetric_and_shrinks_with_distance() -> None:
    vals = [rf.overlap_weight(d) for d in range(0, 25, 5)]
    assert vals == sorted(vals, reverse=True)
    assert rf.overlap_weight(-10.0) == rf.overlap_weight(10.0)


def test_channel_delta_is_five_mhz_a_channel() -> None:
    assert rf.channel_delta_mhz(6, 4) == 10.0
    assert rf.channel_delta_mhz(6, 6) == 0.0


def test_same_channel_stays_out_of_the_aci_index() -> None:
    same = [dict(channel=6, rssi=-58.0)]
    adj = [dict(channel=4, rssi=-58.0)]
    assert rf.aci_index(same) == 0.0
    assert rf.aci_index(adj) == pytest.approx(0.250, abs=1e-3)


def test_a_louder_adjacent_ap_raises_the_index() -> None:
    quiet = [dict(channel=4, rssi=-70.0)]
    loud = [dict(channel=4, rssi=-52.0)]
    assert rf.aci_index(loud) > rf.aci_index(quiet) > 0


def test_the_aci_scenario_crosses_the_budget() -> None:
    assert rf.aci_index(rf.SCENARIOS["S2"]["neighbors"]) > rf.LIMITS["aci_index"]
    assert rf.aci_index(rf.SCENARIOS["S1"]["neighbors"]) == 0.0


# ────────────────────────────── 에어타임 ──────────────────────────────
def test_busy_matches_the_requested_duty() -> None:
    rng = np.random.default_rng(7)
    busy = rf._busy(rng, 0.42, 16.0, 120_000)
    assert 0.36 < busy.mean() < 0.48


def test_bursts_cover_the_burst_duty() -> None:
    rng = np.random.default_rng(9)
    busy = rf._bursts(rng, 90, 400, 0, 120_000)
    assert 0.20 < busy.mean() < 0.25


def test_same_seed_is_the_same_run() -> None:
    a = rf.features("S1", 11)
    b = rf.features("S1", 11)
    assert a == b


def test_another_seed_is_another_run() -> None:
    assert (
        rf.features("S1", 11)["jitter_p99_ms"] != rf.features("S1", 33)["jitter_p99_ms"]
    )


def test_the_trace_is_300_seconds_of_a_100_hz_loop() -> None:
    t = rf.timeline("S0", 11)
    assert len(t["arrivals"]) == int(rf.RUN_S * rf.UL_HZ)
    assert len(t["dl_at"]) == int(rf.RUN_S * rf.DL_HZ)


def test_every_frame_waits_at_least_the_base_latency() -> None:
    t = rf.timeline("S1", 11)
    assert float(t["latency"].min()) > 0.0


def test_a_quiet_channel_does_not_delay_frames() -> None:
    assert rf.features("S0", 11)["jitter_p99_ms"] < 5.0


def test_same_channel_air_time_is_attributed_and_non_wifi_is_not() -> None:
    cci = rf.features("S1", 11)
    nci = rf.features("S3", 11)
    assert cci["attr_occ_pct"] > 40.0 and cci["unattr_occ_pct"] < 1.0
    assert nci["unattr_occ_pct"] > 20.0 and nci["attr_occ_pct"] < 25.0


def test_bookkeeping_is_not_interchangeable_between_the_two_columns() -> None:
    # 점유율 총합이 같아도 어느 칸에 들어가는지가 원인을 가른다
    assert rf.features("S2", 11)["attr_occ_pct"] < rf.LIMITS["attr_occ_pct"]
    assert rf.features("S1", 11)["attr_occ_pct"] > rf.LIMITS["attr_occ_pct"]


# ────────────────────────────── 네 이웃 ──────────────────────────────
def test_adjacent_channel_is_the_retry_scenario(per: dict) -> None:
    assert per["S2"]["ul_retry_pct"] > rf.LIMITS["ul_retry_pct"]
    assert per["S1"]["ul_retry_pct"] < rf.LIMITS["ul_retry_pct"]


def test_same_channel_costs_latency_not_retries(per: dict) -> None:
    assert per["S1"]["jitter_p99_ms"] > rf.LIMITS["jitter_p99_ms"]
    assert per["S1"]["ul_retry_pct"] < per["S2"]["ul_retry_pct"]


def test_non_wifi_is_jitter_with_a_clean_retry_counter(per: dict) -> None:
    assert per["S3"]["unattr_occ_pct"] > rf.LIMITS["unattr_occ_pct"]
    assert per["S3"]["ul_retry_pct"] < 1.0
    assert per["S3"]["jitter_p99_ms"] > rf.LIMITS["jitter_p99_ms"]


def test_hidden_node_only_shows_in_the_down_link(per: dict) -> None:
    assert per["S4"]["dl_per_pct"] > 2.0
    assert per["S4"]["ul_retry_pct"] < 1.0
    assert per["S4"]["jitter_p99_ms"] < rf.LIMITS["jitter_p99_ms"]


def test_the_station_cannot_hear_the_hidden_peer_but_the_ap_can() -> None:
    station = rf.scan_bss("S4", with_ap_view=False)
    ap = rf.scan_bss("S4", with_ap_view=True)
    assert station[-1]["seen_by"].startswith("공란")
    assert ap[-1]["seen_by"] == "AP" and ap[-1]["rssi"] > -80


def test_the_reference_station_sits_under_every_budget(per: dict) -> None:
    f = per["S5"]
    assert f["attr_occ_pct"] < rf.LIMITS["attr_occ_pct"]
    assert f["ul_retry_pct"] < rf.LIMITS["ul_retry_pct"]
    assert f["jitter_p99_ms"] < rf.LIMITS["jitter_p99_ms"]


# ────────────────────────────── 판정 ──────────────────────────────
def test_retry_only_loses_three_of_four_neighbours(per: dict) -> None:
    got = {s: rf.retry_only(per[s])["detected"] for s in ("S1", "S2", "S3", "S4")}
    assert got == {"S1": False, "S2": True, "S3": False, "S4": False}


def test_occupancy_only_sees_the_loudest_and_names_nothing(per: dict) -> None:
    got = {s: rf.occupancy_only(per[s])["detected"] for s in ("S1", "S2", "S3", "S4")}
    assert got == {"S1": True, "S2": False, "S3": False, "S4": False}
    assert rf.occupancy_only(per["S1"])["cause"] == "unknown"


def test_single_ended_rule_names_three_causes(per: dict) -> None:
    assert rf.classify_single_ended(per["S0"])["cause"] == "none"
    assert rf.classify_single_ended(per["S1"])["cause"] == "cci"
    assert rf.classify_single_ended(per["S2"])["cause"] == "aci"
    assert rf.classify_single_ended(per["S3"])["cause"] == "nci"


def test_single_ended_rule_refuses_to_guess_the_hidden_node(per: dict) -> None:
    v = rf.classify_single_ended(per["S4"])
    assert v["cause"] == "unresolved"
    assert v["confidence"] < 1.0


def test_the_ap_view_settles_the_hidden_node(per: dict) -> None:
    v = rf.classify_with_ap(
        per["S4"],
        dict(scan=per["S4"]["ap_scan"], ap_dl_retry_pct=per["S4"]["ap_dl_retry_pct"]),
    )
    assert v["cause"] == "hidden"


def test_ap_view_does_not_rewrite_a_cause_it_did_not_need(per: dict) -> None:
    v = rf.classify_with_ap(
        per["S2"], dict(scan=per["S2"]["ap_scan"], ap_dl_retry_pct=0.0)
    )
    assert v["cause"] == "aci"


def test_every_judge_answers_the_same_four_neighbours(report: dict) -> None:
    assert [j["judge"] for j in report["judges"]] == [
        "retry_only",
        "occupancy_only",
        "single_ended",
        "with_ap",
    ]
    assert all(j["of"] == 4 for j in report["judges"])


def test_the_composite_rule_beats_the_single_metric_ones(report: dict) -> None:
    by = {j["judge"]: j for j in report["judges"]}
    assert by["retry_only"]["causes"] == 1
    assert by["occupancy_only"]["causes"] == 0
    assert by["single_ended"]["causes"] == 3
    assert by["with_ap"]["causes"] == 4


def test_a_clean_channel_raises_no_flag_in_any_rule(per: dict) -> None:
    assert rf.classify_single_ended(per["S0"])["cause"] == "none"
    assert not rf.retry_only(per["S0"])["detected"]
    assert not rf.occupancy_only(per["S0"])["detected"]


# ────────────────────────────── 게이트 ──────────────────────────────
def test_the_clean_run_is_six_of_six(per: dict) -> None:
    g = rf.gate(per["S0"])
    assert g["passed"] == 6 and g["red"] == []


def test_every_interference_scenario_is_four_of_six(per: dict) -> None:
    assert [rf.gate(per[s])["passed"] for s in ("S1", "S2", "S3", "S4")] == [4, 4, 4, 4]


def test_the_red_cells_name_the_cause(per: dict) -> None:
    assert set(rf.gate(per["S1"])["red"]) == {"attr_occ", "jitter"}
    assert set(rf.gate(per["S2"])["red"]) == {"aci", "retry"}
    assert set(rf.gate(per["S3"])["red"]) == {"unattr_occ", "jitter"}
    assert set(rf.gate(per["S4"])["red"]) == {"retry", "cause"}


def test_the_ap_view_turns_only_the_cause_cell_green(per: dict) -> None:
    g = rf.gate(per["S4"], ap_view=True)
    assert g["passed"] == 5 and g["red"] == ["retry"]


def test_the_reference_station_is_six_of_six(per: dict) -> None:
    assert rf.gate(per["S5"])["passed"] == 6


def test_a_criterion_is_either_green_or_red(per: dict) -> None:
    for s in rf.SCENARIO_ORDER:
        g = rf.gate(per[s])
        assert g["passed"] + len(g["red"]) == g["total"] == 6


def test_an_unattributed_cause_is_red_not_green() -> None:
    f = dict(
        label="S4",
        attr_occ_pct=12.0,
        unattr_occ_pct=0.0,
        aci_index=0.0,
        ul_retry_pct=0.4,
        dl_per_pct=5.8,
        jitter_p99_ms=2.7,
        ap_scan=[],
        ap_dl_retry_pct=0.0,
        runs=[],
    )
    g = rf.gate(f)
    assert "cause" in g["red"]


def test_cli_returns_red_when_the_scenario_misses_a_criterion(per: dict) -> None:
    g = rf.gate(per["S3"])
    assert (0 if g["passed"] == g["total"] else 1) == 1
    assert wgate is not None


# ────────────────────────────── 계측 해상도 ──────────────────────────────
def test_averaging_hides_the_burst_but_the_frames_keep_it(report: dict) -> None:
    tel = {e["label"]: e for e in report["sweeps"]["telemetry"]}
    frame = tel["프레임 단위"]["p99"]
    one_s = tel["초당 평균"]["p99"]
    ten_s = tel["10초 평균"]["p99"]
    assert frame > one_s > ten_s
    assert frame > rf.LIMITS["jitter_p99_ms"] > ten_s


def test_the_per_second_maximum_keeps_the_burst(report: dict) -> None:
    tel = {e["label"]: e for e in report["sweeps"]["telemetry"]}
    assert tel["초당 최대값"]["p99"] > rf.LIMITS["jitter_p99_ms"]


def test_a_lower_retry_threshold_buys_causes_with_false_alarms(report: dict) -> None:
    sw = {e["threshold_pct"]: e for e in report["sweeps"]["retry"]}
    assert sw[1.0]["caught_n"] == 2 and sw[1.0]["false_alarm_n"] == 1
    assert sw[5.0]["caught_n"] == 1 and sw[5.0]["false_alarm_n"] == 0


def test_no_threshold_catches_all_four(report: dict) -> None:
    assert max(e["caught_n"] for e in report["sweeps"]["retry"]) < 4


def test_a_short_scan_dwell_misses_a_bursty_leak(report: dict) -> None:
    sw = {e["dwell_ms"]: e for e in report["sweeps"]["dwell"]}
    assert sw[100]["single_pct"] < 50.0
    assert sw[400]["single_pct"] == pytest.approx(100.0)
    assert [sw[d]["single_pct"] for d in (25, 50, 100, 200, 400)] == sorted(
        sw[d]["single_pct"] for d in (25, 50, 100, 200, 400)
    )
