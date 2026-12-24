"""14편 — 야간 게이트의 판정 산술과 뮤턴트 앵커를 고정한다.

여기서 지키는 것은 **판정 도구 자체**다. 결정적 실패와 간헐 실패를 잘못 가르면 회귀를
'또 플레이키'로 넘기거나 오탐으로 CI를 계속 세운다. 시간 문턱이 틀리면 초록이어야 할 밤이
빨간불이 되고, 뮤턴트 앵커가 썩으면 검출력 측정이 조용히 0을 가리킨다. 모두 순수 함수에서 잡힌다.

시뮬레이션은 돌리지 않는다(게이트 1회 실행은 tests/e2e 가 맡는다).
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from experiments import nightly_gate as ng
from experiments.nightly_gate import (
    MUTANTS,
    ContractSource,
    DockerSource,
    RunOutcome,
    adjudicate,
    apply_mutant,
    load_jitter_p99,
    parse_junit,
    runs_needed_for,
    timing_budget,
    wilson_upper,
)

ROOT = Path(__file__).resolve().parents[2]


def _outcome(
    index: int, failing: list[str], wall: float = 1.5, checks: int = 3
) -> RunOutcome:
    names = {f"check{i}" for i in range(checks)} | set(failing)
    return RunOutcome(
        index=index,
        passed=not failing,
        checks={n: n not in failing for n in sorted(names)},
        wall_s=wall,
        artifact_dir=Path("/tmp/run"),
    )


# ────────────────────────────── JUnit 읽기 ──────────────────────────────
def test_junit_reading_keeps_names_unique_and_marks_failures(tmp_path) -> None:
    xml = """<?xml version="1.0"?>
<testsuites><testsuite name="s" tests="3">
  <testcase classname="tests.e2e.test_a" name="test_one" time="0.1"/>
  <testcase classname="tests.e2e.test_a" name="test_two" time="0.2">
    <failure message="boom">trace</failure>
  </testcase>
  <testcase classname="tests.e2e.test_b" name="test_three" time="0.3">
    <error message="import">trace</error>
  </testcase>
</testsuite></testsuites>"""
    path = tmp_path / "j.xml"
    path.write_text(xml, encoding="utf-8")
    checks = parse_junit(path)
    assert checks["tests.e2e.test_a::test_one"] is True
    assert checks["tests.e2e.test_a::test_two"] is False
    assert checks["tests.e2e.test_b::test_three"] is False, (
        "error 도 실패로 읽어야 한다"
    )


def test_missing_or_broken_junit_is_empty_not_fatal(tmp_path) -> None:
    assert parse_junit(tmp_path / "nope.xml") == {}
    broken = tmp_path / "b.xml"
    broken.write_text("<testsuites", encoding="utf-8")
    assert parse_junit(broken) == {}


def test_contract_source_turns_a_missing_junit_into_a_failed_check(tmp_path) -> None:
    """pytest 가 수집 단계에서 죽으면 junit 이 없다 — 그 침묵이 초록이 되면 안 된다."""
    source = ContractSource(tmp_path, timeout_s=60.0)
    outcome = source.run(0, ng.Bundle(tmp_path / "b", "b", ng.Policy()))
    assert not outcome.passed
    assert outcome.checks == {"pytest_collected_and_passed": False}


# ────────────────────────────── 다회 판정 ──────────────────────────────
def test_all_green_is_a_pass() -> None:
    verdict = adjudicate([_outcome(i, []) for i in range(5)])
    assert verdict.outcome == "PASS" and verdict.exit_code == 0
    assert verdict.passes == 5


def test_a_check_that_fails_every_run_is_a_regression() -> None:
    verdict = adjudicate([_outcome(i, ["check0"]) for i in range(5)])
    assert verdict.outcome == "REGRESSION" and verdict.exit_code == 1
    assert verdict.deterministic_failures == ["check0"]
    assert verdict.flaky_checks == {}


def test_a_check_that_fails_once_is_flaky_not_a_regression() -> None:
    verdict = adjudicate([_outcome(0, ["check1"]), _outcome(1, []), _outcome(2, [])])
    assert verdict.outcome == "FLAKY" and verdict.exit_code == 2
    assert verdict.flaky_checks == {"check1": 1}
    assert verdict.deterministic_failures == []


def test_strict_mode_makes_any_failure_red() -> None:
    verdict = adjudicate([_outcome(0, ["check1"]), _outcome(1, [])], strict=True)
    assert verdict.outcome == "REGRESSION"


def test_one_run_cannot_separate_flaky_from_regression() -> None:
    verdict = adjudicate([_outcome(0, ["check2"])])
    assert verdict.outcome == "REGRESSION"
    assert "1회뿐" in verdict.reason


def test_different_checks_failing_in_different_runs_stays_flaky() -> None:
    """검사마다 한 번씩 실패해도 '전부 실패'한 검사가 없으면 회귀라고 단정하지 않는다."""
    verdict = adjudicate(
        [_outcome(0, ["check0"]), _outcome(1, ["check1"]), _outcome(2, [])]
    )
    assert verdict.outcome == "FLAKY"
    assert verdict.flaky_checks == {"check0": 1, "check1": 1}


# ────────────────────────────── 신뢰구간 ──────────────────────────────
def test_zero_failures_out_of_five_is_not_zero_percent() -> None:
    assert wilson_upper(0, 5) == pytest.approx(43.4, abs=0.05)
    assert wilson_upper(0, 73) <= 5.0
    assert runs_needed_for(5.0) == 73, (
        "0/59 는 6.1 % 다 — 5 % 를 말하려면 73회가 필요하다"
    )


def test_wilson_upper_shrinks_as_trials_grow() -> None:
    values = [wilson_upper(0, n) for n in (5, 12, 30, 73, 200)]
    assert values == sorted(values, reverse=True)
    assert wilson_upper(5, 5) == 100.0


# ────────────────────────────── 시간 문턱 ──────────────────────────────
def test_threshold_is_built_from_measured_pieces() -> None:
    walls = [3.0, 1.6, 1.5, 1.7, 1.8]
    t = timing_budget(walls, jitter_p99_ms=4.0, headroom_ms=500.0)
    # 웜 중앙값 1.65 + 콜드 페널티 1.35 + 흔들림 0.012 + 여유 0.5
    assert t["warm_median_s"] == pytest.approx(1.65, abs=1e-3)
    assert t["cold_penalty_s"] == pytest.approx(1.35, abs=1e-3)
    assert t["jitter_margin_s"] == pytest.approx(0.012, abs=1e-3)
    assert t["threshold_s"] == pytest.approx(3.512, abs=1e-3)
    assert t["threshold_pass"] is True


def test_a_budget_written_from_the_first_run_is_too_tight() -> None:
    """첫 실행값을 그대로 예산으로 쓰면 웜 실행이 그걸 넘을 수 있다 — 그게 오탐이다."""
    walls = [1.6, 1.7, 1.65, 1.9]
    t = timing_budget(walls, jitter_p99_ms=0.0, headroom_ms=500.0)
    assert t["cold_budget_s"] == pytest.approx(1.6)
    assert t["over_cold_budget"] == 3, "1.6 s 예산인데 1.9 s 실행이 있다"
    assert t["threshold_s"] == pytest.approx(2.2, abs=1e-3), (
        "웜 중앙값 + 여유로 잡으면 넘지 않는다"
    )
    assert t["threshold_pass"] is True


def test_rounded_budget_counts_the_runs_a_human_number_would_fail() -> None:
    walls = [1.6, 1.62, 1.58, 2.2]
    t = timing_budget(walls, jitter_p99_ms=0.0)
    assert t["rounded_budget_s"] == 2.0
    assert t["over_rounded_budget"] == 1


def test_jitter_file_is_read_and_missing_file_is_zero(tmp_path) -> None:
    payload = {"worst_p99_ms_by_rate": {"10hz": 2.954, "100hz": 0.151}}
    path = tmp_path / "jitter.json"
    path.write_text(json.dumps(payload), encoding="utf-8")
    assert load_jitter_p99(path) == pytest.approx(2.954)
    assert load_jitter_p99(tmp_path / "none.json") == 0.0
    broken = tmp_path / "broken.json"
    broken.write_text("{", encoding="utf-8")
    assert load_jitter_p99(broken) == 0.0


# ────────────────────────────── 뮤턴트 ──────────────────────────────
def test_every_mutant_anchor_still_exists() -> None:
    """앵커가 썩으면 캠페인이 '결함을 심었다'고 거짓말한다."""
    for mutant in MUTANTS:
        text = (ROOT / mutant.path).read_text(encoding="utf-8")
        assert mutant.old in text, f"{mutant.mid}: 앵커가 사라졌다({mutant.path})"
        assert mutant.new != mutant.old


def test_applying_a_mutant_changes_exactly_one_place(tmp_path) -> None:
    tree = tmp_path / "tree"
    (tree / "sim").mkdir(parents=True)
    source = ROOT / "sim" / "ros2_bridge.py"
    (tree / "sim" / "ros2_bridge.py").write_text(
        source.read_text(encoding="utf-8"), encoding="utf-8"
    )
    mutant = next(m for m in MUTANTS if m.mid == "scan-frame-id")
    before = (tree / mutant.path).read_text(encoding="utf-8").count(mutant.old)
    apply_mutant(tree, mutant)
    after = (tree / mutant.path).read_text(encoding="utf-8")
    assert mutant.new in after and after.count(mutant.old) == before - 1


def test_a_missing_anchor_raises_instead_of_silently_doing_nothing(tmp_path) -> None:
    (tmp_path / "sim").mkdir()
    target = tmp_path / "sim" / "ros2_bridge.py"
    target.write_text("# 빈 파일\n", encoding="utf-8")
    with pytest.raises(AssertionError, match="앵커"):
        apply_mutant(tmp_path, MUTANTS[0])


# ────────────────────────────── 실행 경로 ──────────────────────────────
def test_docker_source_runs_the_probe_with_an_artifacts_dir() -> None:
    """컨테이너 경로는 증적 디렉터리를 **컨테이너 안 상대 경로**로 넘겨야 호스트에 떨어진다."""
    source = DockerSource(ROOT)
    cmd = source.command_for("reports/nightly/day14/run1")
    assert cmd[:6] == [
        "docker",
        "compose",
        "-f",
        "docker/docker-compose.yml",
        "--profile",
        "e2e",
    ]
    assert "bash docker/e2e/run_e2e.sh" in " ".join(cmd) or cmd[-6:-4] == [
        "bash",
        "docker/e2e/run_e2e.sh",
    ]
    assert "--ros2-only" in cmd and "--artifacts-dir" in cmd
    assert cmd[cmd.index("--artifacts-dir") + 1] == "reports/nightly/day14/run1"


def test_docker_source_reports_missing_docker_as_a_failure(
    tmp_path, monkeypatch
) -> None:
    source = DockerSource(ROOT, timeout_s=5.0)
    monkeypatch.setattr(ng.subprocess, "run", _raise_filenotfound)
    outcome = source.run(0, ng.Bundle(tmp_path / "b", "b", ng.Policy()))
    assert not outcome.passed and outcome.checks == {"docker_available": False}
    assert "docker" in outcome.error


def _raise_filenotfound(*_a, **_kw):
    raise FileNotFoundError("docker")
