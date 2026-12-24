"""호스트 버스 병목·로그 타임스탬프 동기화 모델과 게이트의 성질을 고정한다(무선 FW QA #12).

여기서 지키는 것은 다섯 가지다.

  · **점유율 ≠ 지연** — 점유율이 예산 안(55.6 %)이어도 버스트가 길면 큐 대기가 20 ms를 넘고,
    같은 40 % 점유율에서 버스트 길이만 키워도 대기가 따라 커진다.
  · **손실과 지연** — 링 버퍼를 키우면 손실은 조금 줄고 지연은 커진다. 처리량은 속도로만 오른다.
  · **오프셋의 조각** — 부팅 오프셋·드리프트·큐 대기·직렬화·USB 폴링. 부팅 1회 보정으로는
    드리프트가 안 빠지고, 1 Hz 동기 펄스는 드리프트를 지우지만 큐 대기는 남긴다.
  · **큐 지연 보상(M4)** — 동기 펄스 + DUT가 기록한 큐 대기를 빼면 버스 시나리오 전부에서
    잔차가 1.35 ms 안팎(USB 폴링 지터)으로 떨어진다.
  · **게이트** — 합격 수가 아니라 빨간 칸의 이름이 원인이다. S1·S2·S4는 3/6, S3은 4/6으로
    빨간 칸 조합이 서로 다르다.
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import numpy as np
import pytest

from experiments.wireless.day12 import bus_sync as bs
from experiments.wireless.day12 import gate as wgate

REPO = Path(__file__).resolve().parents[2]


@pytest.fixture(scope="module")
def report() -> dict:
    return bs.run(seeds=bs.SEEDS)


@pytest.fixture(scope="module")
def per(report: dict) -> dict:
    return report["scenarios"]


# ────────────────────────────── 기본 상수와 버스 ──────────────────────────────
def test_line_time_on_the_wire_is_80_bytes_at_115200() -> None:
    assert bs.LINE_TX_MS == pytest.approx(80 * 10 / 115200 * 1000, abs=1e-9)
    assert bs.LINE_TX_MS == pytest.approx(6.944, abs=0.002)


def test_ring_holds_51_lines() -> None:
    assert bs.RING_BYTES // bs.LINE_BYTES == 51


def test_merge_intervals_joins_overlaps_and_sorts() -> None:
    arr = np.array([[10.0, 20.0], [0.0, 5.0], [4.0, 8.0], [20.0, 25.0], [30.0, 31.0]])
    out = bs.merge_intervals(arr)
    assert out.tolist() == [[0.0, 8.0], [10.0, 25.0], [30.0, 31.0]]


def test_merge_intervals_empty() -> None:
    assert bs.merge_intervals(np.zeros((0, 2))).shape == (0, 2)


def test_periodic_blocks_count_and_clip_at_run_end() -> None:
    blocks = bs.periodic_blocks(dict(burst_ms=4.0, period_ms=100.0), run_ms=250.0)
    assert len(blocks) == 3
    assert blocks[0].tolist() == [0.0, 4.0]
    assert blocks[-1].tolist() == [200.0, 204.0]
    clipped = bs.periodic_blocks(dict(burst_ms=50.0, period_ms=100.0), run_ms=250.0)
    assert clipped[-1].tolist() == [200.0, 250.0]


def test_periodic_blocks_none_is_empty() -> None:
    assert bs.periodic_blocks(None).shape == (0, 2)


def test_bus_occupancy_from_the_spec() -> None:
    assert bs.bus_occupancy_pct(bs.SCENARIOS["S0"]["spi"]) == pytest.approx(4.0)
    assert bs.bus_occupancy_pct(bs.SCENARIOS["S2"]["spi"]) == pytest.approx(72.0)
    assert bs.bus_occupancy_pct(bs.SCENARIOS["S3"]["sdio"]) == pytest.approx(
        25 / 45 * 100, abs=0.1
    )
    assert bs.bus_occupancy_pct(None) == 0.0


def test_next_free_outside_a_block_does_not_wait() -> None:
    s = np.array([10.0, 50.0])
    e = np.array([20.0, 60.0])
    assert bs.next_free(5.0, s, e) == 5.0
    assert bs.next_free(20.0, s, e) == 20.0
    assert bs.next_free(45.0, s, e) == 45.0


def test_next_free_inside_a_block_returns_its_end() -> None:
    s = np.array([10.0, 50.0])
    e = np.array([20.0, 60.0])
    assert bs.next_free(12.0, s, e) == 20.0
    assert bs.next_free(59.9, s, e) == 60.0


def test_next_free_without_blocks_is_identity() -> None:
    assert bs.next_free(3.3, np.zeros(0), np.zeros(0)) == 3.3


def test_scenario_blocks_are_merged_and_sorted() -> None:
    blocks = bs.scenario_blocks(bs.SCENARIOS["S2"])
    assert len(blocks) > 0
    assert np.all(np.diff(blocks[:, 0]) > 0)
    assert np.all(blocks[1:, 0] > blocks[:-1, 1])  # no overlap survives the merge


# ────────────────────────────── 로그 사건 스트림 ──────────────────────────────
def test_produce_events_is_reproducible_for_a_seed() -> None:
    a = bs.produce_events(12)
    b = bs.produce_events(12)
    assert np.array_equal(a, b)
    assert not np.array_equal(a, bs.produce_events(23))


def test_base_event_rate_is_about_20_hz() -> None:
    t = bs.produce_events(12, storm=False)
    assert 11_400 <= len(t) <= 12_600
    assert t.min() >= 0.0 and t.max() < bs.RUN_MS
    assert np.all(np.diff(t) >= 0)


def test_storm_adds_about_250_hz_for_8_s_every_30_s() -> None:
    flat = bs.produce_events(12, storm=False)
    storm = bs.produce_events(12, storm=True)
    assert len(storm) - len(flat) == pytest.approx(20 * 8 * 250, rel=0.08)


# ────────────────────────────── 시뮬레이션 한 런 ──────────────────────────────
def test_simulate_is_deterministic() -> None:
    a = bs.simulate(bs.SCENARIOS["S0"], 12)
    b = bs.simulate(bs.SCENARIOS["S0"], 12)
    assert a["loss_pct"] == b["loss_pct"]
    assert a["queue_p99_ms"] == b["queue_p99_ms"]
    assert a["resid_p99_ms"] == b["resid_p99_ms"]


def test_clean_scenario_loses_nothing() -> None:
    r = bs.simulate(bs.SCENARIOS["S0"], 12)
    assert r["received"] == r["produced"]
    assert r["loss_pct"] == 0.0
    assert r["bus_occ_who"] == "UART"


def test_log_storm_overflows_the_ring_and_drops_lines() -> None:
    r = bs.simulate(bs.SCENARIOS["S1"], 12)
    assert r["loss_pct"] > 20.0
    assert r["received"] < r["produced"]
    assert r["queue_p99_ms"] > 100.0


def test_uart_occupancy_counts_only_transmitted_lines() -> None:
    r = bs.simulate(bs.SCENARIOS["S1"], 12)
    expect = 100.0 * r["received"] * bs.LINE_TX_MS / bs.RUN_MS
    assert r["uart_occ_pct"] == pytest.approx(expect, rel=1e-9)
    assert r["uart_occ_pct"] < 60.0  # loss hides inside the occupancy budget


def test_spi_burst_is_over_the_occupancy_budget_and_delays_the_logger() -> None:
    r = bs.simulate(bs.SCENARIOS["S2"], 12)
    assert r["spi_occ_pct"] == pytest.approx(72.0)
    assert r["bus_occ_who"] == "SPI"
    assert r["bus_occ_pct"] > bs.LIMITS["bus_occ"]
    assert r["queue_p99_ms"] > bs.LIMITS["queue_p99"]


def test_sdio_burst_stays_inside_the_budget_yet_fails_latency() -> None:
    r = bs.simulate(bs.SCENARIOS["S3"], 12)
    assert r["sdio_occ_pct"] < bs.LIMITS["bus_occ"]
    assert r["bus_occ_pct"] == pytest.approx(r["sdio_occ_pct"])
    assert r["queue_p99_ms"] > bs.LIMITS["queue_p99"]
    assert r["loss_pct"] == 0.0


def test_drift_one_shot_leaves_the_offset_at_150_ppm_times_600_s() -> None:
    r = bs.simulate(bs.SCENARIOS["S4"], 12)
    assert r["drift_est_ppm"] == 0.0
    assert r["drift_err_ppm"] == pytest.approx(150.0)
    assert r["sync_gap_s"] == pytest.approx(bs.RUN_S)
    assert 80.0 < r["resid_p99_ms"]["M3"] < 100.0  # 150 ppm × 600 s = 90 ms
    assert r["resid_p99_ms"]["M1"] == pytest.approx(88.0, abs=3.0)


def test_periodic_sync_estimates_drift_to_within_a_ppm() -> None:
    for key in ("S0", "S5"):
        r = bs.simulate(bs.SCENARIOS[key], 12)
        assert r["drift_err_ppm"] < 1.0
        assert r["sync_anchors"] == 600


def test_method_order_m0_is_dominated_by_the_boot_offset() -> None:
    r = bs.simulate(bs.SCENARIOS["S0"], 12)
    assert r["resid_p99_ms"]["M0"] > 400.0
    assert r["resid_p99_ms"]["M1"] < r["resid_p99_ms"]["M0"] / 20.0


def test_m4_queue_compensation_leaves_only_usb_jitter() -> None:
    for key in ("S0", "S1", "S2", "S3", "S5"):
        r = bs.simulate(bs.SCENARIOS[key], 12)
        assert r["resid_p99_ms"]["M4"] < 2.0
    r2 = bs.simulate(bs.SCENARIOS["S2"], 12)
    assert r2["resid_p99_ms"]["M4"] < r2["resid_p99_ms"]["M3"] / 10.0


def test_m4_cannot_fix_a_missing_sync_pulse() -> None:
    r = bs.simulate(bs.SCENARIOS["S4"], 12)
    assert r["resid_p99_ms"]["M4"] > 80.0


def test_turning_the_sync_pulse_on_fixes_the_same_s4_hardware() -> None:
    once = bs.simulate(bs.SCENARIOS["S4"], 12)
    fixed = bs.simulate(dict(bs.SCENARIOS["S4"], sync="periodic"), 12)
    assert fixed["resid_p99_ms"]["M3"] < 15.0
    assert fixed["drift_err_ppm"] < 1.0
    assert fixed["resid_p99_ms"]["M4"] < 2.0
    assert once["resid_p99_ms"]["M3"] > fixed["resid_p99_ms"]["M3"] * 5


def test_offset_curve_bins_cover_the_run() -> None:
    r = bs.simulate(bs.SCENARIOS["S4"], 12)
    c = r["offset_curve"]
    assert len(c["t_s"]) == len(c["m1_ms"]) == len(c["m3_ms"]) == 20
    assert c["t_s"][0] == pytest.approx(15.0)
    assert c["m1_ms"][-1] > c["m1_ms"][0] + 50.0  # the boot-only offset grows


def test_ring_size_trades_loss_for_wait() -> None:
    small = bs.simulate(bs.SCENARIOS["S1"], 12, ring_bytes=1024)
    big = bs.simulate(bs.SCENARIOS["S1"], 12, ring_bytes=65536)
    assert big["loss_pct"] < small["loss_pct"]
    assert big["queue_max_ms"] > small["queue_max_ms"] * 10


def test_higher_baud_fixes_the_storm_without_touching_the_ring() -> None:
    slow = bs.simulate(bs.SCENARIOS["S1"], 12, baud=115200)
    fast = bs.simulate(bs.SCENARIOS["S1"], 12, baud=460800)
    assert slow["loss_pct"] > 20.0
    assert fast["loss_pct"] == 0.0
    assert fast["queue_p99_ms"] < bs.LIMITS["queue_p99"]


# ────────────────────────────── 게이트 ──────────────────────────────
def test_gate_keys_match_the_labels() -> None:
    g = bs.evaluate(bs.simulate(bs.SCENARIOS["S0"], 12))
    assert [c["key"] for c in g["checks"]] == list(bs.GATE_LABELS)
    assert isinstance(g, dict)


def test_gate_accepts_a_value_exactly_at_the_limit() -> None:
    m = dict(
        bus_occ_pct=60.0,
        bus_occ_who="SPI",
        uart_occ_pct=10.0,
        spi_occ_pct=60.0,
        sdio_occ_pct=1.0,
        loss_pct=0.1,
        produced=1000,
        received=999,
        queue_p99_ms=20.0,
        resid_p99_ms={"M3": 15.0},
        drift_err_ppm=10.0,
        drift_est_ppm=10.0,
        drift_true_ppm=0.0,
        sync_gap_s=2.0,
    )
    assert bs.evaluate(m)["passed"] == 6


def test_report_s0_and_s5_are_six_of_six(per: dict) -> None:
    assert per["S0"]["gate"]["passed"] == 6 and per["S0"]["gate"]["red"] == []
    assert per["S5"]["gate"]["passed"] == 6 and per["S5"]["gate"]["red"] == []


def test_report_s1_red_cells(per: dict) -> None:
    assert per["S1"]["gate"]["passed"] == 3
    assert per["S1"]["gate"]["red"] == ["log_loss", "queue_p99", "resid_p99"]


def test_report_s2_red_cells(per: dict) -> None:
    assert per["S2"]["gate"]["passed"] == 3
    assert per["S2"]["gate"]["red"] == ["bus_occ", "queue_p99", "resid_p99"]


def test_report_s3_red_cells(per: dict) -> None:
    assert per["S3"]["gate"]["passed"] == 4
    assert per["S3"]["gate"]["red"] == ["queue_p99", "resid_p99"]


def test_report_s4_red_cells(per: dict) -> None:
    assert per["S4"]["gate"]["passed"] == 3
    assert per["S4"]["gate"]["red"] == ["resid_p99", "drift_err", "sync_gap"]


def test_the_red_set_is_different_for_each_failing_scenario(per: dict) -> None:
    reds = {s: tuple(per[s]["gate"]["red"]) for s in ("S1", "S2", "S3", "S4")}
    assert len(set(reds.values())) == 4
    assert per["S3"]["gate"]["passed"] > per["S2"]["gate"]["passed"]


def test_gate_cli_exit_codes_match_the_scenario() -> None:
    ok = subprocess.run(
        [
            sys.executable,
            "-m",
            "experiments.wireless.day12.gate",
            "--scn",
            "S0",
            "--seeds",
            "1",
        ],
        cwd=REPO,
        capture_output=True,
        text=True,
    )
    bad = subprocess.run(
        [
            sys.executable,
            "-m",
            "experiments.wireless.day12.gate",
            "--scn",
            "S2",
            "--seeds",
            "1",
        ],
        cwd=REPO,
        capture_output=True,
        text=True,
    )
    assert ok.returncode == 0 and "S0: 6/6" in ok.stdout
    assert bad.returncode == 1 and "RED" in bad.stdout and "S2: 3/6" in bad.stdout


# ────────────────────────────── 스윕 ──────────────────────────────
def test_baud_sweep_is_monotonic_and_230_4k_still_drops_a_little(report: dict) -> None:
    sw = report["sweeps"]["baud"]
    loss = [e["loss_pct"] for e in sw]
    assert all(a >= b for a, b in zip(loss, loss[1:]))
    by = {e["baud"]: e for e in sw}
    assert by[460800]["loss_pct"] == 0.0 and by[921600]["loss_pct"] == 0.0
    assert 0.05 < by[230400]["loss_pct"] < 5.0
    assert by[230400]["uart_occ_pct"] > by[460800]["uart_occ_pct"]


def test_ring_sweep_loss_falls_while_max_wait_rises(report: dict) -> None:
    sw = report["sweeps"]["ring"]
    loss = [e["loss_pct"] for e in sw]
    wait = [e["queue_max_ms"] for e in sw]
    assert all(a >= b for a, b in zip(loss, loss[1:]))
    assert all(a <= b for a, b in zip(wait, wait[1:]))
    assert sw[-1]["loss_pct"] > 1.0  # 64 KB still loses lines
    assert sw[-1]["queue_max_ms"] > 5000.0  # and waits seconds


def test_burst_sweep_keeps_occupancy_and_grows_wait(report: dict) -> None:
    sw = report["sweeps"]["burst"]
    assert all(e["bus_occ_pct"] == pytest.approx(40.0, abs=0.1) for e in sw)
    wait = [e["queue_p99_ms"] for e in sw]
    assert all(a <= b + 0.5 for a, b in zip(wait, wait[1:]))
    assert wait[-1] > wait[0] * 3
    assert sw[0]["gate_passed"] == 6 and sw[-1]["gate_passed"] < 6


def test_drift_sweep_one_shot_grows_and_pulse_stays_flat(report: dict) -> None:
    sw = report["sweeps"]["drift"]
    once = [e["once_resid_p99_ms"] for e in sw]
    per = [e["periodic_resid_p99_ms"] for e in sw]
    assert all(a < b for a, b in zip(once[2:], once[3:]))
    assert max(per) < bs.LIMITS["resid_p99"]
    assert max(e["periodic_drift_err_ppm"] for e in sw) < 1.0
    assert once[-1] > 100.0


def test_sync_interval_sweep_is_flat_up_to_a_minute(report: dict) -> None:
    sw = report["sweeps"]["sync_interval"]
    assert all(e["resid_p99_ms"] < bs.LIMITS["resid_p99"] for e in sw)
    assert all(e["drift_err_ppm"] < 2.0 for e in sw)
    anchors = [e["anchors"] for e in sw]
    assert anchors == sorted(anchors, reverse=True)
    assert sw[-1]["anchors"] == 10 and sw[-1]["interval_s"] == 60.0


def test_report_has_s4_synced_reference(report: dict) -> None:
    fix = report["s4_synced"]
    assert fix["drift_ppm"] == 150.0
    assert fix["resid_p99_ms"]["M3"] < bs.LIMITS["resid_p99"]
    assert fix["resid_p99_ms"]["M4"] < 2.0
    assert len(fix["offset_curve"]["m3_ms"]) == 20


def test_report_is_json_serialisable(report: dict) -> None:
    blob = json.dumps(report, ensure_ascii=False, default=str)
    assert len(blob) > 10_000
    assert '"scenarios"' in blob and '"sweeps"' in blob


def test_gate_module_exposes_the_same_scenarios() -> None:
    assert wgate.SCENARIO_ORDER == bs.SCENARIO_ORDER
    assert bs.SCENARIO_ORDER == ["S0", "S1", "S2", "S3", "S4", "S5"]
