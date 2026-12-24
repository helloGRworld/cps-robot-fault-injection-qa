"""Day 10 — Docker E2E 자산이 서로 맞물리는지 정적으로 검사한다.

실제 컨테이너 실행은 `docker compose ... run --rm e2e` 가 한다. 여기서는 **자산이 조용히
어긋나는 것**을 막는다: 이미지 이름·DOMAIN_ID·스크립트 경로·전달 인자·fallback 분기. 스크립트는
`bash -n` 과 `--print-plan` 을 실제로 실행해 확인한다(rclpy 가 없는 이 환경이 곧 fallback 경로의 증거다).
"""

from __future__ import annotations

import json
import os
import py_compile
import subprocess
import sys
from pathlib import Path

import yaml

from tests.e2e.stub_ros2 import REPO_ROOT

DOCKERFILE = REPO_ROOT / "docker" / "Dockerfile"
COMPOSE = REPO_ROOT / "docker" / "docker-compose.yml"
RUN_SCRIPT = REPO_ROOT / "docker" / "e2e" / "run_e2e.sh"
PROBE = REPO_ROOT / "docker" / "e2e" / "ros2_e2e_probe.py"


# ────────────────────────────── Dockerfile ──────────────────────────────
def test_dockerfile_targets_the_ros2_runtime_the_nodes_need():
    text = DOCKERFILE.read_text(encoding="utf-8")
    assert "FROM ros:humble-ros-base" in text, (
        "rclpy·ROS2 메시지 패키지가 없는 베이스 이미지다"
    )
    assert "MUJOCO_GL=osmesa" in text, (
        "헤드리스 렌더링 설정이 빠졌다(디스플레이 없는 CI)"
    )
    assert "requirements.txt" in text and "pip install" in text
    assert "ROS_DOMAIN_ID=42" in text


def test_the_import_path_reaches_the_qa_packages_from_the_e2e_directory():
    """프로브는 `python3 docker/e2e/ros2_e2e_probe.py` 로 **파일 경로** 실행된다.

    그러면 sys.path[0] 이 docker/e2e 가 되어 저장소 루트의 `fault_injector`·`sim` 이 사라진다
    (a9b8621 의 CI e2e 잡: `ModuleNotFoundError: No module named 'fault_injector'`).
    컨테이너는 Dockerfile 의 ENV 로, 호스트는 run_e2e.sh 의 export 로 같은 자리를 메운다.
    """
    dockerfile = DOCKERFILE.read_text(encoding="utf-8")
    assert "PYTHONPATH=/workspace" in dockerfile, (
        "컨테이너의 파이썬이 저장소 루트를 못 본다"
    )

    script = RUN_SCRIPT.read_text(encoding="utf-8")
    assert "export PYTHONPATH" in script, (
        "run_e2e.sh 가 루트를 import 경로에 넣지 않는다"
    )

    # 동작까지 본다: cwd 를 docker/e2e 로 두는 것이 프로브 실행과 같은 조건이다.
    code = "import fault_injector.proxy_node, sim.mujoco_sim, sim.ros2_bridge"
    base = {
        k: v for k, v in os.environ.items() if k not in ("PYTHONPATH", "PYTHONHOME")
    }
    without = subprocess.run(
        [sys.executable, "-c", code],
        cwd=PROBE.parent,
        capture_output=True,
        text=True,
        env=base,
    )
    if (
        without.returncode != 0
    ):  # 저장소가 패키지로 설치된 환경에서는 이 재현이 서지 않는다
        assert "fault_injector" in (without.stderr or ""), without.stderr
    fixed = subprocess.run(
        [sys.executable, "-c", code],
        cwd=PROBE.parent,
        capture_output=True,
        text=True,
        env={**base, "PYTHONPATH": str(REPO_ROOT)},
    )
    assert fixed.returncode == 0, f"루트를 넣어도 임포트가 깨진다: {fixed.stderr}"


# ────────────────────────────── compose ──────────────────────────────
def test_compose_defines_a_separate_e2e_service_on_its_own_domain():
    config = yaml.safe_load(COMPOSE.read_text(encoding="utf-8"))
    services = config["services"]
    assert "ros2-sim" in services and "e2e" in services

    dev = services["ros2-sim"]["environment"]
    e2e = services["e2e"]["environment"]
    assert dev["ROS_DOMAIN_ID"] == "42"
    assert e2e["ROS_DOMAIN_ID"] == "43", (
        "E2E 가 개발 셸과 같은 도메인을 쓰면 서로의 토픽을 본다"
    )
    assert e2e["MUJOCO_GL"] == "osmesa"
    assert services["e2e"]["command"] == ["bash", "docker/e2e/run_e2e.sh"]
    assert services["e2e"]["working_dir"] == "/workspace"
    assert any(
        str(volume).startswith("..:/workspace") for volume in services["e2e"]["volumes"]
    )
    assert services["e2e"].get("profiles") == ["e2e"], (
        "프로필이 없으면 `up` 이 E2E 를 함께 띄운다"
    )


# ────────────────────────────── 스크립트 ──────────────────────────────
def test_run_script_has_valid_syntax_and_is_executable():
    assert RUN_SCRIPT.stat().st_mode & 0o111, (
        "실행 비트가 없으면 compose command 가 깨진다"
    )
    result = subprocess.run(
        ["bash", "-n", str(RUN_SCRIPT)], capture_output=True, text=True
    )
    assert result.returncode == 0, result.stderr


def test_run_script_plan_reports_both_branches():
    result = subprocess.run(
        ["bash", str(RUN_SCRIPT), "--print-plan"],
        capture_output=True,
        text=True,
        cwd=REPO_ROOT,
    )
    assert result.returncode == 0, result.stderr
    assert "repo = " in result.stdout and "rclpy = " in result.stdout
    if "rclpy = 0" in result.stdout:
        assert "pytest -q tests/e2e" in result.stdout, (
            "rclpy 없을 때 계약 테스트로 대체하지 않는다"
        )
    else:
        assert "ros2_e2e_probe.py" in result.stdout


def test_run_script_refuses_ros2_only_when_rclpy_is_missing():
    """이 환경(rclpy 없음)에서 실제로 fallback 이 도는지 — pytest 를 부르는지만 본다."""
    probe = subprocess.run(
        ["python3", "-c", "import rclpy"], capture_output=True, text=True
    )
    if probe.returncode == 0:
        return  # 컨테이너 안에서는 이 분기가 의미 없다
    result = subprocess.run(
        ["bash", str(RUN_SCRIPT), "--print-plan"],
        capture_output=True,
        text=True,
        cwd=REPO_ROOT,
    )
    assert "pytest -q tests/e2e" in result.stdout
    forced = subprocess.run(
        ["bash", str(RUN_SCRIPT), "--ros2-only"],
        capture_output=True,
        text=True,
        cwd=REPO_ROOT,
    )
    assert forced.returncode == 3, (
        "--ros2-only 는 rclpy 가 없으면 조용히 통과하면 안 된다"
    )
    assert "rclpy" in forced.stderr


# ────────────────────────────── 프로브 ──────────────────────────────
def test_probe_compiles_and_covers_the_four_topics():
    py_compile.compile(str(PROBE), doraise=True)
    text = PROBE.read_text(encoding="utf-8")
    for topic in (
        "/cmd_vel_in",
        "/cmd_vel",
        "/odom_faulty",
        "/scan_faulty",
        "/estop",
        "/estop_state",
    ):
        assert topic in text, f"프로브가 {topic} 을 확인하지 않는다"
    assert "MultiThreadedExecutor" in text, (
        "노드 3개를 동시에 돌리려면 멀티스레드 실행기가 필요하다"
    )


def test_probe_without_rclpy_exits_with_a_clear_code():
    result = subprocess.run(
        ["python3", str(PROBE), "--json"], capture_output=True, text=True, cwd=REPO_ROOT
    )
    assert result.returncode == 3, (
        "rclpy 가 없는데 0(성공)으로 끝나면 CI 가 거짓 초록이 된다"
    )
    payload = None
    for line in result.stdout.splitlines():
        line = line.strip()
        if line.startswith("{"):
            payload = json.loads(line)
    assert payload is None or payload.get("ok") is False
