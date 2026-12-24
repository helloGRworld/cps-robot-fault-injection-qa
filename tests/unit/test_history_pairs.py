"""PokéWorld 실험(`experiments/history_pairs.py`)의 성질을 고정한다(Day 10).

여기서 지키는 것은 세 가지다.

  · **Persistence** — 단절·센서 코루션 중에도 안전 상태가 유지되고, 자세가 끊기지 않으며, 복귀 후
    같은 목표를 계속 추구한다. 시드 3개에서 모두.
  · **Paired History** — 같은 자세·시각에 도착한 세 세계는 이후 궤적이 비트 단위로 같다(이력 누수 없음).
    비교기는 실제로 차이를 잡아낸다(음성 대조).
  · **No replay** — 해제 전에 보낸 명령이 해제 후 로봇을 깨우는 경로를 진단하고, 전송 가드가 0 으로 만든다.

시뮬레이션은 진짜로 돌린다(MuJoCo). 한 실행이 0.2 s 남짓이라 스위트에 얹을 만하다.
"""

from __future__ import annotations

import json

import pytest

from experiments.history_pairs import (
    DEFAULT_SEEDS,
    PAIR_DIVERGE_T,
    PASS_POSE_JUMP_M,
    AuditedTransport,
    Delivery,
    StampedInjector,
    World,
    execute,
    main,
    paired_nominal,
    persistence_script,
    probe,
    replay_audit,
    run_paired,
    run_persistence,
    run_stale,
    seeds_check,
    spike_profile,
    stale_script,
    PAIR_DURATION,
)
from sim.ros2_bridge import Twist


# ────────────────────────────── 송신 시각 보존 ──────────────────────────────
def test_stamped_injector_returns_send_times_in_delivery_order():
    injector = StampedInjector()
    injector.transmit("cmd_vel", Twist(0.1, 0.0), 0.0)
    injector.transmit("cmd_vel", Twist(0.2, 0.0), 0.1)
    injector.transmit("cmd_vel", Twist(0.3, 0.0), 0.2)

    assert injector.receive_stamped("cmd_vel", -0.1) == []
    first = injector.receive_stamped("cmd_vel", 0.0)
    assert [(sent, cmd.linear_x) for sent, cmd in first] == [(0.0, 0.1)]
    rest = injector.receive_stamped("cmd_vel", 1.0)
    assert [cmd.linear_x for _sent, cmd in rest] == [0.2, 0.3]


def test_delivery_age_is_the_send_to_arrival_gap():
    assert Delivery(at=1.8, sent=1.1, linear=0.3).age_s == pytest.approx(0.7)


# ────────────────────────────── Persistence ──────────────────────────────
@pytest.fixture(scope="module")
def persistence_runs():
    return [run_persistence(seed) for seed in DEFAULT_SEEDS]


def test_k_of_three_seeds_pass(persistence_runs):
    for run in persistence_runs:
        assert run["passed"], f"seed {run['seed']} 실패: {run['checks']}"
        assert all(run["checks"].values()), run["checks"]
    assert sum(1 for run in persistence_runs if run["passed"]) == 3


def test_seeds_check_reports_the_fraction(persistence_runs):
    block = seeds_check(DEFAULT_SEEDS)
    assert block["k"] == 3 and block["pass_rate"] == "3/3" and block["passed"] is True


def test_safe_state_is_held_while_the_link_is_hidden(persistence_runs):
    """단절 중 E-Stop 은 유지되고, 밀린 프레임이 몰려 와도 로봇을 움직이지 않는다."""
    metrics = persistence_runs[0]["metrics"]
    assert metrics["max_drive_while_stopped_mps"] == 0.0
    assert metrics["estop_latched_across_blackout"] is True
    assert metrics["safe_state_held"] is True
    assert persistence_runs[0]["audit"]["state_sequence"] == [
        "NOMINAL",
        "ESTOP",
        "NOMINAL",
    ]


def test_pose_never_teleports_and_odometry_clock_keeps_running(persistence_runs):
    for run in persistence_runs:
        metrics = run["metrics"]
        assert metrics["pose_jump_m"] <= PASS_POSE_JUMP_M
        assert metrics["pose_continuous"] is True
        assert metrics["odom_stamps_monotonic"] is True


def test_sensor_corruption_is_real_and_seed_dependent(persistence_runs):
    """코루션이 실제로 걸렸고, 시드가 실현값을 바꾼다 — k/3 이 형식적인 반복이 아니다."""
    errors = [run["metrics"]["odom_error_rms_m"] for run in persistence_runs]
    assert all(0.02 < error < 0.08 for error in errors), errors
    assert len(set(errors)) > 1, f"시드가 바뀌었는데 odom 오차가 같다: {errors}"


def test_distance_is_lost_but_the_goal_is_still_pursued(persistence_runs):
    run = persistence_runs[0]
    metrics, baseline = run["metrics"], run["baseline"]
    assert metrics["distance_m"] == pytest.approx(0.606, abs=0.02)
    assert baseline["distance_m"] == pytest.approx(0.989, abs=0.02)
    assert run["lost_distance_m"] == pytest.approx(0.384, abs=0.02)
    assert metrics["resumed"] is True and metrics["resumed_m"] > 0.2
    assert metrics["final_x_m"] > 0.55


def test_a_single_disruption_makes_exactly_one_stop(persistence_runs):
    for run in persistence_runs:
        assert run["audit"]["stop_episodes"] == 1, "끝난 정지가 다시 울렸다"
        assert run["audit"]["replayed_after_release"] == 0
        assert run["audit"]["estop_releases"] == 1


def test_persistence_is_deterministic_per_seed():
    first = run_persistence(101)
    second = run_persistence(101)
    assert first["metrics"] == second["metrics"]
    assert first["audit"] == second["audit"]
    assert first["lost_distance_m"] == second["lost_distance_m"]


def test_guard_does_not_change_a_healthy_recovery():
    """가드는 해제 이전 프레임만 버린다 — 정상 복귀(해제 후 새 명령)에는 영향이 없어야 한다."""
    guarded = run_persistence(101, guard=True)
    assert guarded["passed"] is True
    assert guarded["audit"]["guarded_drops"] == 0
    assert guarded["metrics"]["distance_m"] == pytest.approx(
        run_persistence(101)["metrics"]["distance_m"]
    )


# ────────────────────────────── No replay ──────────────────────────────
def test_stale_command_replays_after_an_estop_release_without_a_guard():
    result = run_stale(DEFAULT_SEEDS[0])
    metrics = result["metrics"]
    assert result["passed"] is False
    assert metrics["replayed_after_release"] == 1
    assert metrics["replay_age_max_s"] == pytest.approx(0.72, abs=0.02), (
        "묵은 명령의 나이"
    )
    assert metrics["moved_after_release_m"] > 0.1, "묵은 명령이 로봇을 실제로 움직였다"
    assert metrics["first_applied_at_s"] == pytest.approx(1.6, abs=0.03)


def test_transport_guard_zeroes_the_replay():
    result = run_stale(DEFAULT_SEEDS[0], guard=True)
    metrics = result["metrics"]
    assert result["passed"] is True
    assert metrics["replayed_after_release"] == 0
    assert metrics["guarded_drops"] >= 1
    assert metrics["moved_after_release_m"] < 0.02, "가드가 켜졌는데도 로봇이 나아갔다"


def test_replay_audit_only_counts_applied_frames_after_a_release():
    world = execute(
        stale_script,
        duration=2.4,
        seed=101,
        profile=spike_profile(101, first=0.8, duration=0.8, loss=0.0),
    )
    audit = replay_audit(world)
    applied = [d for d in world.transport.deliveries if d.applied]
    assert audit["applied_frames"] == len(applied)
    # 해제 전 도착분은 정상 주행이고, 해제 뒤에 인가된 프레임만 '재생' 후보다
    release_t = world.event_time("estop_released")
    assert release_t is not None
    replayed = [d for d in applied if d.at >= release_t and d.sent < release_t]
    assert len(replayed) == audit["replayed_after_release"] == 1
    assert replayed[0].sent < release_t
    assert all(
        d.at >= release_t for d in applied if d.sent < release_t and d.at >= release_t
    )


# ────────────────────────────── Paired History ──────────────────────────────
@pytest.fixture(scope="module")
def paired_runs():
    return run_paired(DEFAULT_SEEDS[0])


def test_paired_worlds_reach_the_same_state_by_different_histories(paired_runs):
    assert paired_runs["histories_differ"] is True
    assert "ESTOP" in paired_runs["pairs"]["after_estop"]["history"]
    assert "WATCHDOG_STOP" in paired_runs["pairs"]["after_watchdog"]["history"]
    assert paired_runs["nominal_history"] == "NOMINAL"


def test_identical_current_state_yields_a_bit_identical_future(paired_runs):
    assert paired_runs["identical_futures"] is True
    for name in ("after_estop", "after_watchdog"):
        pair = paired_runs["pairs"][name]
        assert pair["same_state_at_divergence"] is True, f"{name}: 분기점 자세가 다르다"
        assert pair["pose_gap_at_divergence_m"] == 0.0
        assert pair["fingerprint_identical"] is True, (
            f"{name}: 이후 궤적이 이력 때문에 달라졌다"
        )
        assert pair["max_deviation_after_m"] == 0.0


def test_paired_fingerprint_detects_a_different_future():
    """비교기 음성 대조 — 입력이 다르면 지문이 달라져야 한다(동일 판정이 공허하지 않다)."""

    def slower(world: World) -> None:
        world.hold(0.3, 0.0, 1.0)
        world.hold(0.0, 1.0, PAIR_DIVERGE_T)
        world.hold(0.2, PAIR_DIVERGE_T, PAIR_DURATION)

    base = execute(paired_nominal, duration=PAIR_DURATION, seed=101)
    other = execute(slower, duration=PAIR_DURATION, seed=101)
    assert base.trace.fingerprint(PAIR_DIVERGE_T) != other.trace.fingerprint(
        PAIR_DIVERGE_T
    )


def test_watchdog_world_stops_once_and_recovers_once():
    world = execute(
        lambda w: (
            w.hold(0.3, 0.0, 1.0),
            w.hold(0.0, 1.0, 1.06),
            w.hold(0.3, PAIR_DIVERGE_T, PAIR_DURATION),
        ),
        duration=PAIR_DURATION,
        seed=101,
    )
    audit = replay_audit(world)
    assert audit["stop_episodes"] == 1
    assert world.state_sequence() == ["NOMINAL", "WATCHDOG_STOP", "NOMINAL"]


# ────────────────────────────── 스위트·CLI 계약 ──────────────────────────────
def test_probe_exposes_what_the_robot_suite_asserts():
    facts = probe(DEFAULT_SEEDS)
    assert facts["persistence_pass"] == "3/3"
    assert facts["persistence_all_passed"] is True
    assert facts["replay"]["unguarded_frames"] > 0
    assert facts["replay"]["guarded_frames"] == 0
    assert facts["paired"]["identical_futures"] is True
    assert facts["paired"]["histories_differ"] is True


def test_cli_json_and_report_file(capsys, tmp_path, monkeypatch):
    import experiments.history_pairs as module

    monkeypatch.setattr(module, "REPORT_DIR", tmp_path)
    assert main(["paired", "--json", "--write"]) == 0
    out = capsys.readouterr().out
    payload = json.loads(
        out[out.index("{") : out.index("\n[report]")] if "[report]" in out else out
    )
    assert payload["paired"]["identical_futures"] is True
    written = json.loads((tmp_path / "history_pairs.json").read_text(encoding="utf-8"))
    assert written["paired"]["pairs"]["after_estop"]["fingerprint_identical"] is True


def test_audited_transport_keeps_the_bridge_protocol():
    """러너가 보는 다섯 메서드가 그대로다 — 전송 shim 교체가 로봇 코드를 건드리지 않는다."""
    world = World(seed=0)
    assert isinstance(world.transport, AuditedTransport)
    for name in (
        "poll_cmd_vel",
        "poll_estop",
        "publish_odom",
        "publish_scan",
        "publish_estop_state",
    ):
        assert callable(getattr(world.transport, name))
    world.advance(0.2)
    assert world.trace.t and len(world.trace.t) == len(world.trace.state)
