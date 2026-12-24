"""15편 — 기본값 계약 검사가 14편의 생존 뮤턴트를 잡는지 고정한다.

14편의 야간 게이트는 **행동**을 봤고, 그래서 `BridgeConfig()` 의 기본 정지 시간이 0.5 s 에서
0.75 s 로 바뀐 것은 아무도 보지 않았다. 여기서 고정하는 것은 두 가지다.

1. 스펙에서 유도한 허용 구간이 실제 상태기계의 거동과 맞는가 — 정지 지연은 계산이 아니라
   `ROS2BridgeCore` 를 제어 주기 격자로 돌려 잰 값이다.
2. 기본값 뮤턴트 7종이 그 검사들에 걸리는가(어떤 검사가 잡는지까지).

`tests/unit/test_safety_defaults_snapshot.py` 는 다른 목적이다 — 범위 안이어도 합의값이 아닌
변경을 사람 앞으로 끌고 오는 스냅샷이다. 둘을 한 파일에 두면 "검출"과 "검토"가 섞인다.
"""

from __future__ import annotations

import dataclasses
from pathlib import Path

import pytest

from experiments import default_contract as dc
from sim.ros2_bridge import BridgeConfig

ROOT = Path(__file__).resolve().parents[2]


# ────────────────────────────── 계약 파일과 유도 규칙 ──────────────────────────────
def test_contract_file_is_readable_and_versioned() -> None:
    contract = dc.load_contract()
    assert contract.version >= 4
    assert "watchdog_timeout_s" in contract.defaults
    lo, hi = contract.band("watchdog_timeout_s")
    assert (lo, hi) == pytest.approx((0.205, 0.73)), (
        "하한 2주기+흔들림 · 상한 정지 예산 - 제어 1주기"
    )


def test_band_rejects_a_field_without_a_derivation_rule() -> None:
    with pytest.raises(KeyError):
        dc.load_contract().band("does_not_exist")


def test_bands_are_derived_from_the_spec_not_duplicated() -> None:
    """스펙 숫자를 바꾸면 구간도 따라 움직여야 한다 — 두 곳에 적힌 숫자는 곧 갈라진다."""
    contract = dc.load_contract()
    spec = dict(contract.spec)
    spec["stop_budget_s"] = 1.0
    wider = dc.Contract(contract.version, contract.updated, spec, contract.defaults)
    assert wider.band("watchdog_timeout_s")[1] == pytest.approx(0.98)
    spec["estop_detect_budget_s"] = 4.0
    slower = dc.Contract(contract.version, contract.updated, spec, contract.defaults)
    assert slower.band("estop_state_rate_hz")[0] == pytest.approx(0.75)


# ────────────────────────────── 실제 상태기계로 잰 정지 지연 ──────────────────────────────
def test_default_timeout_stops_half_a_second_after_the_stream_breaks() -> None:
    contract = dc.load_contract()
    s = stop = dc.stop_latency(
        BridgeConfig(),
        resend_period=contract.spec["cmd_resend_period_s"],
        control_period=contract.spec["control_period_s"],
    )
    assert stop["stop_latency_s"] == pytest.approx(0.5, abs=1e-6)
    assert stop["state"] == "WATCHDOG_STOP"
    assert stop["trips"] == 1
    assert stop["stop_latency_s"] <= s["config_timeout_s"] + 1e-9


def test_the_75_mutant_only_misses_because_the_control_loop_quantises_the_stop() -> (
    None
):
    """0.75 s 로 늘리면 정지 명령은 37.5번째 틱이 아니라 38번째 틱에 나간다 — 예산을 넘는다."""
    contract = dc.load_contract()
    stop = dc.stop_latency(
        BridgeConfig(watchdog_timeout_s=0.75),
        resend_period=contract.spec["cmd_resend_period_s"],
        control_period=contract.spec["control_period_s"],
    )
    assert stop["stop_latency_s"] == pytest.approx(0.76, abs=1e-6)
    assert stop["stop_latency_s"] > contract.spec["stop_budget_s"], "예산 0.75 s 초과"


def test_one_lost_packet_does_not_stop_the_robot_at_the_shipped_default() -> None:
    contract = dc.load_contract()
    lost = dc.false_trip_on_lost_packet(
        BridgeConfig(),
        resend_period=contract.spec["cmd_resend_period_s"],
        control_period=contract.spec["control_period_s"],
        lateness_s=contract.spec["cmd_lateness_p99_s"],
    )
    assert lost["trips"] == 0
    assert lost["dropped_gap_s"] == pytest.approx(0.205, abs=1e-6)


def test_a_short_timeout_stops_on_a_single_lost_packet() -> None:
    """10 Hz 스트림에서 한 패킷이 빠지면 간격이 0.2 s 를 넘는다 — 0.1 s 타임아웃은 그걸 고장으로 읽는다."""
    contract = dc.load_contract()
    lost = dc.false_trip_on_lost_packet(
        BridgeConfig(watchdog_timeout_s=0.1),
        resend_period=contract.spec["cmd_resend_period_s"],
        control_period=contract.spec["control_period_s"],
        lateness_s=contract.spec["cmd_lateness_p99_s"],
    )
    assert lost["trips"] >= 1


# ────────────────────────────── 나머지 기본값 ──────────────────────────────
def test_postmortem_ring_buffer_keeps_the_agreed_events() -> None:
    contract = dc.load_contract()
    buf = dc.postmortem_events(contract, BridgeConfig())
    assert buf["kept"] == 512
    assert buf["kept"] >= contract.spec["postmortem_events_min"]


def test_bridge_clamp_stays_under_the_mechanical_limit() -> None:
    contract = dc.load_contract()
    clamp = dc.clamp_ceiling(contract, BridgeConfig())
    assert clamp["accepted"] == pytest.approx(0.5)
    assert clamp["clamped"] == 1


def test_all_checks_pass_with_the_shipped_default() -> None:
    results = dc.run_checks()
    assert len(results) == 8
    assert dc.checks_as_dict(results) == {r.name: True for r in results}


# ────────────────────────────── 뮤턴트 검출 ──────────────────────────────
MUTANT_CONFIGS = {
    "watchdog-default-750": (
        {"watchdog_timeout_s": 0.75},
        "watchdog_stops_within_budget",
    ),
    "watchdog-default-1000": (
        {"watchdog_timeout_s": 1.0},
        "watchdog_stops_within_budget",
    ),
    "watchdog-default-100": (
        {"watchdog_timeout_s": 0.1},
        "watchdog_no_false_trip_on_lost_packet",
    ),
    "linear-cap-700": ({"max_linear_speed": 0.7}, "linear_cap_below_mechanical_limit"),
    "scan-rate-2hz": ({"scan_rate_hz": 2.0}, "scan_rate_meets_lidar_and_cpu_budget"),
    "estop-rate-500mhz": (
        {"estop_state_rate_hz": 0.5},
        "estop_heartbeat_detects_within_budget",
    ),
    "event-log-64": ({"event_log_limit": 64}, "postmortem_buffer_holds_events"),
    "ground-truth-on": (
        {"publish_ground_truth": True},
        "ground_truth_off_in_production",
    ),
}


@pytest.mark.parametrize("mid", sorted(MUTANT_CONFIGS))
def test_each_default_mutant_is_caught_by_a_named_check(mid: str) -> None:
    override, expected = MUTANT_CONFIGS[mid]
    results = dc.checks_as_dict(
        dc.run_checks(config=dataclasses.replace(BridgeConfig(), **override))
    )
    assert results[expected] is False, f"{mid} 를 {expected} 가 잡지 못한다"


def test_every_mutant_anchor_still_exists_and_changes_one_place() -> None:
    for mutant in dc.DEFAULT_MUTANTS:
        text = (ROOT / mutant.path).read_text(encoding="utf-8")
        assert mutant.old in text, f"{mutant.mid}: 앵커가 사라졌다({mutant.path})"
        assert text.count(mutant.old) == 1, (
            f"{mutant.mid}: 앵커가 여러 곳에 있다 — 한 곳만 바뀐다고 말할 수 없다"
        )
        assert mutant.new != mutant.old


def test_a_missing_anchor_raises_instead_of_silently_doing_nothing(tmp_path) -> None:
    (tmp_path / "sim").mkdir()
    (tmp_path / "sim" / "ros2_bridge.py").write_text("# 빈 파일\n", encoding="utf-8")
    with pytest.raises(AssertionError, match="앵커"):
        dc.apply_mutant(tmp_path, dc.DEFAULT_MUTANTS[0])


def test_the_campaign_covers_every_mutant_in_every_suite() -> None:
    assert set(dc.SUITES) == {"e2e", "default-contract", "snapshot"}
    for name, spec in dc.SUITES.items():
        assert "argv" in spec and isinstance(spec["checks"], int), name
    assert "tests/e2e" in dc.SUITES["e2e"]["argv"]
