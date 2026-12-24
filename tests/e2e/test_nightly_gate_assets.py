"""14편 — 야간 E2E 게이트의 자산이 서로 맞물리는지 정적으로 검사한다.

실제 컨테이너 실행은 CI 야간 잡(`nightly-e2e-gate`)이 한다. 여기서는 **조용히 어긋나는 것**을
막는다: 프로브의 증적 인자 · 진입 스크립트의 전달 · 워크플로의 잡 구성 · 보존 정책의 연결.
`_write_artifacts` 는 실제로 호출해 네 파일이 떨어지는지까지 본다(rclpy 없이 돈다).
"""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

import yaml

from tests.e2e.docker_e2e_helpers import load_probe_module

REPO_ROOT = Path(__file__).resolve().parents[2]
PROBE = REPO_ROOT / "docker" / "e2e" / "ros2_e2e_probe.py"
RUN_SCRIPT = REPO_ROOT / "docker" / "e2e" / "run_e2e.sh"
CI = REPO_ROOT / ".github" / "workflows" / "ci.yml"


# ────────────────────────────── 프로브의 증적 ──────────────────────────────
def test_probe_writes_the_four_pieces_a_night_failure_needs(tmp_path) -> None:
    probe = load_probe_module()
    result = {
        "ok": False,
        "checks": {"moved": False},
        "notes": ["discovery=ok"],
        "error": "명령이 흘렀는데 로봇이 0.010 m 밖에 안 움직였다",
    }
    timeline = [
        {"t": 0.0, "event": "nodes_up", "nodes": 3},
        {"t": 4.1, "event": "verdict", "ok": False},
    ]
    topics = {
        "topics": {
            "/cmd_vel": {
                "types": ["geometry_msgs/msg/Twist"],
                "publishers": 1,
                "subscribers": 1,
            }
        }
    }
    env = {"ros_distro": "humble", "python": "3.10.12", "cpu_count": 2}

    probe._write_artifacts(str(tmp_path), result, timeline, topics, env)

    for name in ("probe.json", "timeline.jsonl", "topics.json", "env.json"):
        assert (tmp_path / name).is_file(), (
            f"{name} 이 없다 — 야간 실패의 현장이 사라진다"
        )
    assert (
        json.loads((tmp_path / "probe.json").read_text(encoding="utf-8"))["ok"] is False
    )
    events = [
        json.loads(line)
        for line in (tmp_path / "timeline.jsonl")
        .read_text(encoding="utf-8")
        .splitlines()
    ]
    assert [e["event"] for e in events] == ["nodes_up", "verdict"]
    assert (
        json.loads((tmp_path / "env.json").read_text(encoding="utf-8"))["ros_distro"]
        == "humble"
    )


def test_probe_never_fails_the_run_just_because_evidence_cannot_be_written(
    tmp_path,
) -> None:
    probe = load_probe_module()
    blocked = tmp_path / "as-a-file"
    blocked.write_text("not a directory", encoding="utf-8")
    probe._write_artifacts(
        str(blocked / "sub"), {"ok": True}, [], {}, {}
    )  # 예외가 나면 실패한다


def test_probe_declares_the_artifact_flag_and_the_four_files() -> None:
    text = PROBE.read_text(encoding="utf-8")
    assert "--artifacts-dir" in text
    for name in ("probe.json", "timeline.jsonl", "topics.json", "env.json"):
        assert name in text, f"프로브가 {name} 을 쓰지 않는다"


# ────────────────────────────── 진입 스크립트 ──────────────────────────────
def test_run_script_plan_shows_where_evidence_goes() -> None:
    result = subprocess.run(
        [
            "bash",
            str(RUN_SCRIPT),
            "--print-plan",
            "--artifacts-dir",
            "reports/nightly/run1",
        ],
        capture_output=True,
        text=True,
        cwd=REPO_ROOT,
    )
    assert result.returncode == 0, result.stderr
    assert "artifacts = reports/nightly/run1" in result.stdout


def test_run_script_still_has_valid_syntax() -> None:
    assert (
        subprocess.run(["bash", "-n", str(RUN_SCRIPT)], capture_output=True).returncode
        == 0
    )


# ────────────────────────────── 워크플로 ──────────────────────────────
def _jobs() -> dict:
    return yaml.safe_load(CI.read_text(encoding="utf-8"))["jobs"]


def test_the_nightly_job_exists_and_only_runs_on_the_night_schedule() -> None:
    jobs = _jobs()
    assert "nightly-e2e-gate" in jobs
    job = jobs["nightly-e2e-gate"]
    assert "schedule" in job["if"] and "workflow_dispatch" in job["if"]
    assert job["timeout-minutes"] <= 45, "5회 × 컨테이너를 45분 안에 가둔다"


def test_the_nightly_job_measures_jitter_before_it_judges_time() -> None:
    steps = _jobs()["nightly-e2e-gate"]["steps"]
    joined = "\n".join(str(s.get("run", "")) for s in steps)
    assert "experiments/jitter_probe.py" in joined
    assert "experiments/nightly_gate.py --source docker --repeats 5" in joined
    assert "--jitter reports/jitter/jitter.json" in joined


def test_the_nightly_job_uploads_evidence_even_when_it_is_red() -> None:
    steps = _jobs()["nightly-e2e-gate"]["steps"]
    uploads = [
        s for s in steps if str(s.get("uses", "")).startswith("actions/upload-artifact")
    ]
    assert uploads, "증적을 올리지 않으면 야간 빨간불에는 아무것도 남지 않는다"
    assert any(s.get("if") == "always()" for s in uploads)
    assert any(
        "reports/nightly/" in str(s.get("with", {}).get("path", "")) for s in uploads
    )
    assert any(int(s.get("with", {}).get("retention-days", 0)) >= 30 for s in uploads)


def test_the_smoke_job_is_still_there() -> None:
    """야간 판정으로 승격했다고 해서 푸시마다 도는 스모크를 없애면 안 된다."""
    jobs = _jobs()
    assert "e2e" in jobs and "ros2 docker e2e smoke" == jobs["e2e"]["name"]
