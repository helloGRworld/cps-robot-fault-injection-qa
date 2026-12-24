"""실험 스크립트의 판정 산술과 산출물 형식을 고정한다(Day 8 편입).

시뮬레이션은 돌리지 않는다 — 여기서 지키는 것은 **판정 도구 자체**다. Wilson 구간이 틀리면
게이트의 통과/실패가 틀리고, JUnit 구조가 틀리면 CI 가 결과를 읽지 못하며, 뮤턴트 앵커가
썩으면 mutation score 가 조용히 의미를 잃는다. 모두 순수 함수·XML 수준에서 잡힌다.
"""

from __future__ import annotations

import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

from experiments import gate, mutants, replay


# ────────────────────────────── Wilson 구간 ──────────────────────────────
def test_wilson_interval_stays_inside_zero_and_hundred() -> None:
    low, high = gate.wilson_interval(0, 40)  # 0/40 — 점추정 0 % 지만 상한은 열려 있다
    assert low == 0.0 and 0.0 < high < 15.0
    low, high = gate.wilson_interval(40, 40)
    assert high == 100.0 and low > 85.0  # 40/40 — 하한도 100 에 붙지 않는다


def test_wilson_interval_covers_the_point_estimate() -> None:
    for trips, trials in ((1, 36), (15, 20), (3, 5)):
        low, high = gate.wilson_interval(trips, trials)
        assert low <= 100.0 * trips / trials <= high


def test_wilson_interval_without_trials_is_uninformative_not_zero() -> None:
    assert gate.wilson_interval(0, 0) == (0.0, 100.0)


def test_threshold_ok_reads_the_operator() -> None:
    assert gate.threshold_ok(4.9, "<=", 5.0)
    assert not gate.threshold_ok(5.1, "<=", 5.0)
    assert gate.threshold_ok(90.0, ">=", 90.0)
    assert not gate.threshold_ok(89.9, ">=", 90.0)


# ────────────────────────────── 게이트 판정 ──────────────────────────────
def _check(
    metric: str, op: str, threshold: float, cases: list[dict], rule: str = "point"
) -> gate.Check:
    c = gate.Check(
        cid="unit",
        scenario="hold",
        loss_pct=0.0,
        jitter_ms=0.0,
        seeds=len(cases),
        seed0=0,
        metric=metric,
        op=op,
        threshold=threshold,
        budget_s=1.0,
        why="단위 테스트",
    )
    c.cases = cases
    c.rule = rule
    c.elapsed_s = 0.5
    return c


def test_trip_rate_counts_runs_with_at_least_one_trip() -> None:
    cases = [
        {
            "seed": i,
            "watchdog_trips": 1 if i < 2 else 0,
            "distance_m": 1.0,
            "stop_reaction_s": None,
            "gap_max_ms": 600.0,
        }
        for i in range(8)
    ]
    c = _check("trip_rate_pct", "<=", 5.0, cases)
    assert c.trips == 2
    assert c.value == 25.0
    assert not c.ok()
    assert c.detail()["trip_seeds"] == [0, 1]


def test_bound_rule_needs_the_whole_interval_under_the_threshold() -> None:
    # 0/8 은 점추정 0 % 지만 상한이 32 % 대라 5 % 예산을 '증명'하지 못한다.
    cases = [
        {
            "seed": i,
            "watchdog_trips": 0,
            "distance_m": 1.0,
            "stop_reaction_s": None,
            "gap_max_ms": 100.0,
        }
        for i in range(8)
    ]
    c = _check("trip_rate_pct", "<=", 5.0, cases)
    assert c.ok("point")
    assert not c.ok("bound")


def test_certify_seed_block_is_wide_enough_for_the_bound_rule() -> None:
    """야간 certify 시드 수는 Wilson 구간이 기준을 통과할 수 있는 최소치여야 한다.

    줄이면 `--rule bound` 가 밤마다 빨간불이 되고(0/72 상한 5.1 % > 예산 5 %), 늘리면
    야간 잡 시간만 늘어난다. 실제 통과 여부는 고정 시드 블록을 돌려야 알 수 있지만,
    시드 수만으로 안 되는 경우는 여기서 먼저 막는다.
    """
    checks = {c.cid: c for c in gate.build_gate("certify")}
    nominal = checks["nominal_no_false_alarm"]
    _, high = gate.wilson_interval(0, nominal.seeds)
    assert high <= nominal.threshold, (
        f"0/{nominal.seeds} 상한 {high:.1f} % > 예산 {nominal.threshold:g} %"
    )

    detect = checks["loss60_detected"]
    low, _ = gate.wilson_interval(detect.seeds - 3, detect.seeds)  # 3건은 놓쳐도
    assert low >= detect.threshold, (
        f"{detect.seeds - 3}/{detect.seeds} 하한 {low:.1f} % < 기준 {detect.threshold:g} %"
    )


def test_p95_metric_is_order_statistic_and_missing_reactions_are_maxed() -> None:
    reacts = [0.5, 0.4, 0.6, 0.45] * 5
    cases = [
        {
            "seed": i,
            "watchdog_trips": 1,
            "distance_m": 1.0,
            "stop_reaction_s": r,
            "gap_max_ms": 600.0,
        }
        for i, r in enumerate(reacts)
    ]
    c = _check("reaction_p95_s", "<=", 0.6, cases)
    assert c.value == 0.6
    assert c.ok()
    empty = _check(
        "reaction_p95_s",
        "<=",
        0.6,
        [
            {
                "seed": 0,
                "watchdog_trips": 1,
                "distance_m": 1.0,
                "stop_reaction_s": None,
                "gap_max_ms": 600.0,
            }
        ],
    )
    assert (
        empty.value == 999.0 and not empty.ok()
    )  # 반응이 하나도 없으면 통과시키지 않는다


# ────────────────────────────── JUnit XML ──────────────────────────────
def test_gate_junit_is_shaped_for_ci_and_carries_the_threshold(tmp_path: Path) -> None:
    cases = [
        {
            "seed": i,
            "watchdog_trips": 1 if i < 2 else 0,
            "distance_m": 1.0,
            "stop_reaction_s": None,
            "gap_max_ms": 700.0,
        }
        for i in range(40)
    ]
    failing = _check("trip_rate_pct", "<=", 1.0, cases)  # 2/40 = 5 % → 실패해야 한다
    passing = _check("distance_max_m", "<=", 2.0, cases)
    out = tmp_path / "gate.xml"
    gate.write_junit(
        [failing, passing],
        out,
        {
            "suite_name": "robot-qa-gate",
            "hostname": "unit",
            "timestamp": "2026-12-07T21:00:00",
            "watchdog_ms": 500.0,
            "properties": {
                "gate.threshold.false_alarm_pct": 5.0,
                "env.python": "3.12.0",
            },
        },
    )

    root = ET.parse(out).getroot()
    assert root.tag == "testsuites"
    suite = root.find("testsuite")
    assert suite is not None and suite.get("tests") == "2"

    tags = [child.tag for child in suite]
    # Ant JUnit 스키마: properties 는 testcase 보다 먼저, system-out/err 는 맨 끝
    assert tags.index("properties") < tags.index("testcase")
    assert tags[-2:] == ["system-out", "system-err"]

    props = {p.get("name"): p.get("value") for p in suite.iter("property")}
    assert all(isinstance(v, str) for v in props.values())
    assert props["check.unit.trip_rate_pct"] == "5.0"
    assert props["check.unit.wilson95_high_pct"]

    failed_cases = [
        c for c in suite.findall("testcase") if c.find("failure") is not None
    ]
    assert len(failed_cases) == 1
    message = failed_cases[0].find("failure").get("message")  # type: ignore[union-attr]
    assert (
        "trip_rate_pct <= 1" in message
        and "CI95" in message
        and "단위 테스트" in message
    )


# ────────────────────────────── 리플레이 판정 ──────────────────────────────
@pytest.mark.parametrize(
    ("trips", "breached", "expected"),
    [
        (0, True, "MISSED_BREACH"),  # 임계값을 넘겼는데 정지가 없다 — 놓친 것
        (1, False, "EARLY_TRIP"),  # 임계값 아래에서 울렸다 — 오탐
        (1, True, "DETECTED"),
        (0, False, "NOT_EXERCISED"),
    ],
)
def test_replay_verdict_names_the_failure_kind(
    trips: int, breached: bool, expected: str
) -> None:
    detail = {
        "trips": trips,
        "breached": breached,
        "age_max_ms": 620.0 if breached else 300.0,
        "watchdog_ms": 500.0,
        "margin_ms": -120.0 if breached else 200.0,
    }
    assert replay.verdict(detail)["kind"] == expected


# ────────────────────────────── 뮤턴트 앵커 ──────────────────────────────
def test_every_mutant_anchor_still_matches_the_safety_core_exactly_once() -> None:
    source = (
        Path(gate.__file__).resolve().parents[1] / "sim" / "ros2_bridge.py"
    ).read_text(encoding="utf-8")
    assert len(mutants.MUTANTS) == 8
    for mutant in mutants.MUTANTS:
        assert source.count(mutant["old"]) == 1, (
            f"{mutant['id']} 앵커가 소스와 어긋났다"
        )


def test_apply_mutant_refuses_a_stale_anchor() -> None:
    with pytest.raises(RuntimeError):
        mutants.apply_mutant(
            "def f(): pass\n", {"id": "MX", "old": "not here", "new": ""}
        )
    patched = mutants.apply_mutant(
        "if age >= self.config.watchdog_timeout_s:\n",
        {
            "id": "MX",
            "old": "if age >= self.config.watchdog_timeout_s:",
            "new": "if False:",
        },
    )
    assert patched.startswith("if False:")
