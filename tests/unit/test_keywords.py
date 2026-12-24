"""Robot Framework 키워드 계층 회귀 — 라이브러리가 CLI 데모와 같은 판을 보는가 (Day 6).

이 파일이 고정하는 계약은 두 가지다.

1. **얇은 래퍼라는 것.** 키워드로 돌린 폐루프는 `fault_injector.proxy_node.run_case()` 로 돌린
   것과 지표가 같아야 한다. 여기가 갈라지면 "CI 에서 통과한 시나리오가 CLI 재현과 다르다"는
   가장 나쁜 상태가 된다 — 같은 부품(`SimBridgeRunner` + `FaultInjectingTransport` +
   `FaultInjector`)을 쓰는지, 명령 스케줄이 `SimBridgeRunner.run()` 과 같은 규칙인지를 숫자로
   확인한다(`test_hold_matches_cli_baseline`, `test_handover_reproduces_cli_numbers`).
2. **시나리오가 기댈 수 있는 표면.** 키워드 이름·반환값·실패 메시지가 바뀌면 Day 7 시나리오가
   조용히 다른 뜻이 된다. 그래서 키워드 목록과 오류 경로(미기동·미지 지표·값 없음·대기 초과)를
   함께 고정한다.

Robot Framework 가 설치돼 있지 않아도 이 테스트는 돈다(라이브러리가 pandas 없이 임포트되듯,
RF 데코레이터는 폴백). RF 로 실제 스위트를 돌리는 검증은 `tests/smoke/keywords_smoke.robot` 이다.
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

# Robot Framework 가 라이브러리를 임포트하는 방식과 같게: 라이브러리 디렉터리를 경로에 둔다.
if str(Path(__file__).resolve().parents[1] / "keywords") not in sys.path:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "keywords"))

from RobotSimLibrary import RobotSimLibrary

from fault_injector.profiles import BurstLossProfile, SensorDriftProfile, layered
from fault_injector.proxy_node import (
    FaultConfig,
    UniformFaultProfile,
    run_case,
)


@pytest.fixture()
def library() -> RobotSimLibrary:
    """테스트마다 새 키워드 세션(스위트 스코프 인스턴스 1개와 같은 상태)."""
    return RobotSimLibrary()


# ────────────────────────────── 표면 ──────────────────────────────
def test_library_metadata() -> None:
    """RF 가 읽는 메타데이터 — 스코프가 SUITE 여야 스위트 안에서 세션 하나를 공유한다."""
    assert RobotSimLibrary.ROBOT_LIBRARY_SCOPE == "SUITE"
    assert RobotSimLibrary.ROBOT_LIBRARY_VERSION
    assert RobotSimLibrary.ROBOT_LIBRARY_DOC_FORMAT == "ROBOT"


def test_required_keywords_exist() -> None:
    """Day 7 시나리오가 쓰는 키워드가 모두 있다(이름이 곧 계약)."""
    required = {
        "start_robot_sim",
        "stop_robot_sim",
        "send_velocity_command",
        "hold_velocity",
        "inject_handover_spike",
        "inject_burst_loss",
        "inject_sensor_drift",
        "clear_injected_faults",
        "wait_until_safety_state",
        "get_safety_state",
        "get_state_sequence",
        "get_metric",
        "log_metrics",
        "log_metrics_and_stop",
        "engage_emergency_stop",
        "release_emergency_stop",
        "advance_simulation_time",
        "run_pokeworld_probe",
    }
    missing = {
        name for name in required if not callable(getattr(RobotSimLibrary, name, None))
    }
    assert not missing, f"키워드 누락: {sorted(missing)}"


def test_keyword_before_start_fails(library: RobotSimLibrary) -> None:
    """Start 없이 부르면 조용히 0 을 돌려주지 않고, 고칠 방법을 알려주며 실패한다."""
    with pytest.raises(AssertionError, match="Start Robot Sim"):
        library.send_velocity_command(0.3)
    with pytest.raises(AssertionError, match="Start Robot Sim"):
        library.get_metric("distance_m")
    assert library.stop_robot_sim() == {}  # 정지는 여러 번 불러도 안전
    assert library.log_metrics_and_stop() == ""


def test_start_snapshot_reflects_arguments(library: RobotSimLibrary) -> None:
    """Start 는 조건을 그대로 반영하고 t=0 에서 출발한다."""
    snapshot = library.start_robot_sim(
        watchdog_timeout=0.3, control_period=0.02, beams=91, heartbeat=0.05, seed=7
    )
    assert snapshot["sim_time_s"] == 0.0
    assert snapshot["watchdog_timeout_s"] == pytest.approx(0.3)
    assert snapshot["heartbeat_s"] == pytest.approx(0.05)
    assert snapshot["beams"] == 91
    assert snapshot["seed"] == 7
    assert snapshot["injected"] == []


# ────────────────────────────── 주행·안전 ──────────────────────────────
def test_nominal_hold_drives_and_stays_nominal(library: RobotSimLibrary) -> None:
    """장애 없는 하트비트 주행 — 전진하고, 안전정지·유실이 없다."""
    library.start_robot_sim()
    sent = library.hold_velocity(0.3, 1.0)
    assert sent == 10  # 100 ms 하트비트 → 0.0, 0.1, …, 0.9 (duration 직전까지)
    assert library.get_safety_state() == "NOMINAL"
    assert library.get_metric("distance_m") > 0.2
    assert library.get_metric("watchdog_trips") == 0
    assert library.get_metric("loss_pct") == 0.0
    assert library.get_metric("arrival_gap_ms") == pytest.approx(100.0)
    assert library.get_state_sequence() == "NOMINAL"


def test_hold_matches_cli_baseline(library: RobotSimLibrary) -> None:
    """키워드로 돌린 4초 주행이 CLI `run_case(script='hold')` 와 같은 궤적·지표를 낸다."""
    library.start_robot_sim()
    library.hold_velocity(0.3, 4.0)
    metrics = library.stop_robot_sim()

    case = run_case("hold", FaultConfig(seed=0), script="hold", duration=4.0)
    cli = case["metrics"]
    assert metrics["distance_m"] == cli["distance_m"]
    assert metrics["final_x_m"] == cli["final_x_m"]
    assert (
        metrics["cmd_vel"]["delivered"]
        == case["proxy"]["channels"]["cmd_vel"]["delivered"]
    )
    assert metrics["ticks"] == case["summary"]["ticks"]


def test_watchdog_stops_and_recovers_with_new_command(library: RobotSimLibrary) -> None:
    """명령을 끊으면 타임아웃 뒤 정지하고, 새 명령으로만 스스로 복귀한다(옛 명령 재생 없음)."""
    library.start_robot_sim(watchdog_timeout=0.5)
    library.hold_velocity(0.3, 0.5)
    elapsed = library.wait_until_safety_state("WATCHDOG_STOP", timeout=2.0)
    assert 0.4 <= elapsed <= 0.7, f"Watchdog 트리거가 0.5 s 근처가 아니다: {elapsed}"
    assert library.get_metric("watchdog_trips") == 1
    assert library.get_state_sequence() == "NOMINAL → WATCHDOG_STOP"

    library.send_velocity_command(0.3)
    library.wait_until_safety_state("NOMINAL", timeout=1.0)
    assert library.get_metric("watchdog_recoveries") == 1
    assert library.get_state_sequence() == "NOMINAL → WATCHDOG_STOP → NOMINAL"


def test_wait_timeout_reports_state_history(library: RobotSimLibrary) -> None:
    """도달 실패는 그 자체로 FAIL 이어야 하고, 메시지에 현재 상태·이력이 있어야 디버깅이 된다."""
    library.start_robot_sim()
    with pytest.raises(AssertionError) as excinfo:
        library.wait_until_safety_state("ESTOP", timeout=0.2)
    message = str(excinfo.value)
    assert "ESTOP" in message and "NOMINAL" in message and "이력" in message
    with pytest.raises(AssertionError, match="알 수 없는 안전 상태"):
        library.wait_until_safety_state("LANDED", timeout=0.2)


def test_advance_simulation_time_sends_nothing(library: RobotSimLibrary) -> None:
    """무명령 구간이 필요하다 — `Hold Velocity 0` 은 새 명령을 계속 보내므로 "재생 없음" 증명이 안 된다."""
    library.start_robot_sim()
    library.hold_velocity(0.3, 0.5)
    sent_before = library.get_metric("cmd_vel.sent")
    ticks = library.advance_simulation_time(0.6)
    assert ticks == 30
    assert library.get_metric("cmd_vel.sent") == sent_before, "명령을 보냈다"
    assert library.get_safety_state() == "WATCHDOG_STOP"


def test_pokeworld_probe_returns_facts_without_judging(
    library: RobotSimLibrary,
) -> None:
    """실험 계층을 키워드로 부를 수 있고, 판정은 돌려주지 않는다(사실만)."""
    facts = library.run_pokeworld_probe(seeds=1)
    assert facts["persistence_pass"] == "1/1"
    assert facts["persistence_all_passed"] is True
    assert facts["paired"]["identical_futures"] is True
    assert facts["replay"]["unguarded_frames"] > 0
    assert "verdict" not in facts


def test_estop_blocks_commands_until_release(library: RobotSimLibrary) -> None:
    """E-Stop 중에는 명령이 수신만 되고 인가되지 않는다 — 해제 뒤 새 명령으로 다시 움직인다."""
    library.start_robot_sim()
    library.hold_velocity(0.3, 0.3)
    library.engage_emergency_stop()
    assert library.get_safety_state() == "ESTOP"

    library.hold_velocity(0.3, 0.5)
    assert library.get_metric("distance_m") < 0.12, "E-Stop 중에 로봇이 계속 움직였다"
    assert library.get_metric("cmd_vel_rejected") >= 4

    library.release_emergency_stop()
    assert library.get_safety_state() == "NOMINAL"
    library.hold_velocity(0.3, 0.4)
    assert library.get_metric("distance_m") > 0.12
    assert "ESTOP" in library.get_state_sequence()


# ────────────────────────────── 주입 3종 ──────────────────────────────
def test_handover_reproduces_cli_numbers(library: RobotSimLibrary) -> None:
    """핸드오버 스파이크: 링크는 살아 있는데 도착이 멈춰 오탐 정지 — Day 5 수치와 같아야 한다."""
    library.start_robot_sim()
    description = library.inject_handover_spike(period=3.0, duration=0.8, first=1.0)
    assert "handover" in description
    sent = library.hold_velocity(0.3, 4.0)
    metrics = library.stop_robot_sim()

    assert sent == 40  # 제어기는 내내 보냈다
    assert metrics["watchdog_trips"] == 1  # 그런데도 멈췄다
    assert metrics["cmd_vel"]["arrival_gap_ms"]["max"] == pytest.approx(900.0, abs=1.0)
    assert metrics["cmd_vel"]["max_batch"] >= 2  # 재결합 때 프레임이 몰려 왔다
    assert metrics["cmd_vel"]["reordered"] >= 1
    assert metrics["state_sequence_text"] == "NOMINAL → WATCHDOG_STOP → NOMINAL"

    # 같은 조건을 CLI 로 돌린 값과 일치(래퍼가 물리를 바꾸지 않았다)
    config = FaultConfig(seed=0)
    from fault_injector.profiles import HandoverSpikeProfile

    profile = layered(
        UniformFaultProfile(config),
        HandoverSpikeProfile(
            period_s=3.0, duration_s=0.8, first_s=1.0, residual_latency_s=0.02, seed=0
        ),
    )
    case = run_case("handover", config, profile=profile, script="hold", duration=4.0)
    assert metrics["distance_m"] == case["metrics"]["distance_m"]
    assert (
        metrics["cmd_vel"]["max_batch"]
        == case["proxy"]["channels"]["cmd_vel"]["max_batch"]
    )


def test_burst_loss_streak_is_the_signal(library: RobotSimLibrary) -> None:
    """버스트는 유실률이 아니라 연속 길이로 위험하다 — streak 가 Watchdog 을 넘겨야 정지한다."""
    library.start_robot_sim()
    library.inject_burst_loss(first=0.5)
    library.hold_velocity(0.3, 4.0)
    metrics = library.stop_robot_sim()

    assert metrics["watchdog_trips"] >= 1
    assert metrics["cmd_vel"]["max_drop_streak"] >= 5
    assert metrics["cmd_vel"]["loss_pct"] > 30.0
    assert metrics["cmd_vel"]["arrival_gap_ms"]["max"] >= 600.0


def test_sensor_drift_skews_pose_without_stopping(library: RobotSimLibrary) -> None:
    """드리프트는 물리를 건드리지 않는다 — 안전정지 0회, 대신 위치 추정 오차가 자란다."""
    clean = RobotSimLibrary()
    clean.start_robot_sim()
    clean.hold_velocity(0.3, 3.0)
    clean_metrics = clean.stop_robot_sim()

    library.start_robot_sim()
    library.inject_sensor_drift()
    library.hold_velocity(0.3, 3.0)
    metrics = library.stop_robot_sim()

    assert metrics["watchdog_trips"] == 0
    assert metrics["state_sequence_text"] == "NOMINAL"
    assert metrics["odom_noise"]["rms_m"] > 0.02  # 20 mm/s × 3 s 의 RMS
    assert metrics["odom_noise"]["max_m"] > 0.05
    assert metrics["distance_m"] == clean_metrics["distance_m"]  # 물리는 그대로

    config = FaultConfig(seed=0)
    case = run_case(
        "drift",
        config,
        profile=layered(
            UniformFaultProfile(config),
            SensorDriftProfile(odom_drift_mps=0.02, yaw_drift_radps=0.01),
        ),
        script="hold",
        duration=3.0,
    )
    assert metrics["final_x_m"] == case["metrics"]["final_x_m"]


def test_injections_stack_in_order_and_clear(library: RobotSimLibrary) -> None:
    """장애는 겹쳐서 온다 — 두 번째 주입은 첫 번째 위에 얹히고, 해제하면 통과 상태로 돌아간다."""
    library.start_robot_sim()
    library.inject_sensor_drift(odom_mmps=10.0)
    library.inject_burst_loss(first=0.5)
    session = library._require_session()
    injected = session.snapshot()["injected"]
    assert len(injected) == 2
    assert any("drift" in text for text in injected)
    assert any("burst" in text for text in injected)

    library.hold_velocity(0.3, 2.0)
    assert library.get_metric("watchdog_trips") >= 1  # 버스트가 실제로 걸렸다

    library.clear_injected_faults()
    assert library._require_session().snapshot()["injected"] == []


# ────────────────────────────── 지표 ──────────────────────────────
def test_get_metric_paths_and_aliases(library: RobotSimLibrary) -> None:
    """점 표기 경로와 별칭이 같은 값을 가리킨다."""
    library.start_robot_sim()
    library.inject_handover_spike(period=3.0, duration=0.8, first=1.0)
    library.hold_velocity(0.3, 4.0)

    assert library.get_metric("arrival_gap_ms") == library.get_metric(
        "cmd_vel.arrival_gap_ms.max"
    )
    assert library.get_metric("max_batch") == library.get_metric("cmd_vel.max_batch")
    assert library.get_metric("state") == library.get_metric("final_state") == "NOMINAL"
    assert isinstance(library.get_metric("distance_m"), float)
    assert library.get_metric("full_stop_latency_s") >= 0.0
    # 채널을 지정하면 다른 방향도 읽는다
    assert library.get_metric("odom.delivered") > 0
    assert library.get_metric("scan.delivered") > 0


def test_get_metric_unknown_name_lists_alternatives(library: RobotSimLibrary) -> None:
    """오타는 조용한 None 이 아니라, 쓸 수 있는 별칭을 알려주며 실패한다."""
    library.start_robot_sim()
    library.hold_velocity(0.3, 0.2)
    with pytest.raises(AssertionError, match="arrival_gap_ms"):
        library.get_metric("arrival_gap")  # 오타
    with pytest.raises(AssertionError, match="찾을 수 없습니다"):
        library.get_metric("cmd_vel.nope")


def test_get_metric_missing_value_explains_absence(library: RobotSimLibrary) -> None:
    """사건이 없어 값이 없는 지표는 '없음'을 사유와 함께 알려준다(0 으로 속이지 않는다)."""
    library.start_robot_sim()
    library.hold_velocity(0.3, 0.5)
    with pytest.raises(AssertionError, match="값이 없습니다"):
        library.get_metric("stop_distance_m")


def test_log_metrics_writes_report_evidence(library: RobotSimLibrary) -> None:
    """Teardown 이 남기는 요약에 핵심 지표가 한 줄씩 들어간다."""
    library.start_robot_sim()
    library.hold_velocity(0.3, 0.5)
    text = library.log_metrics()
    for token in ("[sim]", "distance=", "cmd_vel", "watchdog="):
        assert token in text
    assert library.log_metrics_and_stop() != ""  # 요약을 남기고 정지
    assert library.stop_robot_sim() == {}  # 이후 정지는 안전


def test_restart_between_tests_resets_state(library: RobotSimLibrary) -> None:
    """Start 를 다시 부르면 새 세션 — 테스트별 Setup 으로 같은 초기 조건을 만들 수 있다."""
    library.start_robot_sim()
    library.hold_velocity(0.3, 0.5)
    library.inject_sensor_drift()
    assert library.get_metric("ticks") == 25

    snapshot = library.start_robot_sim()
    assert snapshot["sim_time_s"] == 0.0
    assert snapshot["injected"] == []
    assert library.get_metric("ticks") == 0
    assert library.get_safety_state() == "NOMINAL"
