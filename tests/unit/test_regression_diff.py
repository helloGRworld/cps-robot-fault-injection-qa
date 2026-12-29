"""회귀 실행 비교 diff 요약기(`qa/regression_diff.py`) 단위·경계 테스트.

시뮬레이션은 돌리지 않는다. 여기서 고정하는 것은 **비교 도구 자체**다 —
실행 JSON 읽기/검증, 신뢰구간 겹침 경계(끝점 맞닿음), rule 부등호로 읽는 개선/악화 방향,
tolerance 경계, 판정 전이(회귀/개선/사라짐/신규), 전체 outcome 우선순위, 비교 가능 판정,
JSON 왕복, Markdown 표, CLI 종료 코드.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from qa import regression_diff as R


# ────────────────────────────── 도우미 ──────────────────────────────
def _row(
    name: str = "nominal_no_false_alarm",
    *,
    passed: bool = True,
    value: float | None = 0.0,
    threshold: float | None = 5.0,
    metric: str = "trip_rate_pct",
    rule: str = "trip_rate_pct <= 5",
    trials: int = 10,
    trips: int = 0,
    ci: tuple[float, float] | None = (0.0, 27.8),
    wall_s: float | None = 4.0,
    budget_s: float | None = 25.0,
    over_budget: bool = False,
) -> dict[str, Any]:
    row: dict[str, Any] = {
        "check": name,
        "scenario": "hold",
        "trials": trials,
        "trips": trips,
        "trip_rate_pct": 100.0 * trips / trials if trials else 0.0,
        "trip_rate_wilson95_pct": list(ci) if ci is not None else None,
        "reaction_p95_s": None,
        "distance_mean_m": 1.8495,
        "metric": metric,
        "value": value,
        "rule": rule,
        "threshold": threshold,
        "passed": passed,
        "wall_s": wall_s,
        "budget_s": budget_s,
        "over_budget": over_budget,
    }
    return row


def _run(
    checks: list[dict[str, Any]],
    *,
    rule: str = "point",
    watchdog_ms: float = 500.0,
    timestamp: str = "2026-12-29T00:00:00",
    extra_props: dict[str, Any] | None = None,
) -> dict[str, Any]:
    props: dict[str, Any] = {
        "gate.rule": rule,
        "gate.watchdog_ms": watchdog_ms,
        "gate.sim_duration_s": 8.0,
        "gate.cmd_period_ms": 100.0,
        "gate.base_latency_ms": 50.0,
        "gate.confidence_level": 0.95,
        "gate.seed_policy": "fixed-block",
    }
    if extra_props:
        props.update(extra_props)
    return {
        "meta": {
            "suite_name": "robot-qa-gate",
            "hostname": "workspace",
            "timestamp": timestamp,
            "watchdog_ms": watchdog_ms,
            "properties": props,
        },
        "checks": checks,
    }


# ────────────────────────────── 상수 · 어휘 ──────────────────────────────
def test_constants_and_vocabulary() -> None:
    assert R.SCHEMA_VERSION == 1
    assert R.STATUSES == (
        "regressed",
        "fixed",
        "removed",
        "added",
        "unchanged_pass",
        "unchanged_fail",
    )
    assert R.OUTCOMES == (
        "REGRESSION",
        "INCOMPARABLE",
        "IMPROVED",
        "MIXED",
        "WORSENED",
        "UNCHANGED",
    )
    assert set(R.STATUS_LABELS) == set(R.STATUSES)
    assert R.COMPARE_PROPERTY_KEYS[0] == "gate.rule"
    assert "gate.watchdog_ms" in R.COMPARE_PROPERTY_KEYS


# ────────────────────────────── 실행 JSON 읽기 ──────────────────────────────
def test_load_run_reads_gate_json_and_meta() -> None:
    run = R.load_run(_run([_row()], rule="point"))
    assert run.label == "<memory>"
    assert run.rule == "point"
    assert run.timestamp == "2026-12-29T00:00:00"
    assert run.order == ("nominal_no_false_alarm",)
    check = run.checks["nominal_no_false_alarm"]
    assert check.passed is True
    assert check.value == 0.0
    assert check.threshold == 5.0
    assert check.trials == 10
    assert check.ci == (0.0, 27.8)
    assert check.over_budget is False


def test_load_run_accepts_path_str_and_bare_list(tmp_path: Path) -> None:
    path = tmp_path / "gate.json"
    path.write_text(json.dumps(_run([_row()])), encoding="utf-8")

    from_path = R.load_run(path)
    from_str = R.load_run(str(path))
    assert from_path.label == "gate.json"
    assert from_str.label == "gate.json"
    assert (
        from_path.checks["nominal_no_false_alarm"]
        == from_str.checks["nominal_no_false_alarm"]
    )

    bare = R.load_run([_row("a"), _row("b")], label="list")
    assert bare.label == "list"
    assert bare.order == ("a", "b")
    assert bare.properties == {}
    assert bare.rule is None
    assert bare.timestamp is None


def test_load_run_custom_label_overrides_filename(tmp_path: Path) -> None:
    path = tmp_path / "gate.json"
    path.write_text(json.dumps(_run([_row()])), encoding="utf-8")
    assert R.load_run(path, label="기준").label == "기준"


def test_load_run_accepts_name_alias_for_check() -> None:
    row = _row()
    row["name"] = row.pop("check")
    run = R.load_run([row])
    assert "nominal_no_false_alarm" in run.checks


def test_load_run_coerces_numeric_strings_and_ignores_bad_optional() -> None:
    row = _row()
    row["value"] = "0.5"
    row["threshold"] = "5"
    row["trials"] = "10"
    row["over_budget"] = "yes"  # bool 이 아니면 None
    run = R.load_run([row])
    check = run.checks["nominal_no_false_alarm"]
    assert check.value == 0.5
    assert check.threshold == 5.0
    assert check.trials == 10
    assert check.over_budget is None


@pytest.mark.parametrize(
    "bad, keyword",
    [
        ({"meta": {}}, "checks"),
        ({"checks": "not-a-list"}, "목록"),
        ({"checks": ["not-a-dict"]}, "객체"),
        ({"checks": [{"passed": True}]}, "이름"),
        ({"checks": [{"check": "x"}]}, "passed"),
        ({"checks": [{"check": "x", "passed": "yes"}]}, "passed"),
        ({"checks": [_row("x"), _row("x")]}, "중복"),
        (42, "JSON"),
    ],
)
def test_load_run_rejects_malformed_input(bad: Any, keyword: str) -> None:
    with pytest.raises(ValueError, match=keyword):
        R.load_run(bad)


# ────────────────────────────── 신뢰구간 경계 ──────────────────────────────
def test_parse_interval_boundaries() -> None:
    assert R.parse_interval(None) is None
    assert R.parse_interval([0, 27.8]) == (0.0, 27.8)
    assert R.parse_interval((10.0, 10.0)) == (10.0, 10.0)  # 폭 0 허용
    with pytest.raises(ValueError, match="뒤집"):
        R.parse_interval(["3.8", "0.0"])
    with pytest.raises(ValueError, match="두 숫자"):
        R.parse_interval([1.0])
    with pytest.raises(ValueError, match="두 숫자"):
        R.parse_interval("0..27")
    with pytest.raises(ValueError, match="숫자"):
        R.parse_interval([None, 5.0])


def test_intervals_overlap_touching_endpoint_is_overlap() -> None:
    assert R.intervals_overlap((0.0, 27.8), (27.8, 60.0)) is True  # 끝점 맞닿음 = 겹침
    assert R.intervals_overlap((0.0, 27.8), (27.9, 60.0)) is False  # 0.1 %p 밖
    assert R.intervals_overlap((27.8, 60.0), (0.0, 27.8)) is True  # 대칭
    assert R.intervals_overlap((5.0, 5.0), (0.0, 5.0)) is True  # 점이 경계 위
    assert R.intervals_overlap((5.0, 5.0), (5.1, 10.0)) is False  # 점이 경계 밖
    assert R.intervals_overlap((1.0, 2.0), (1.0, 2.0)) is True
    assert R.intervals_overlap(None, (0.0, 1.0)) is None
    assert R.intervals_overlap((0.0, 1.0), None) is None


# ────────────────────────────── rule 방향 ──────────────────────────────
def test_rule_direction_reads_inequality() -> None:
    assert R.rule_direction("trip_rate_pct <= 5") == -1
    assert R.rule_direction("trip_rate_pct >= 90") == 1
    assert R.rule_direction("distance_max_m ≤ 0.01") == -1
    assert R.rule_direction("score ≥ 0.9") == 1
    assert R.rule_direction("reaction_p95_s == 0") == 0
    assert R.rule_direction("") == 0


# ────────────────────────────── 검사 하나 비교 ──────────────────────────────
def test_compare_check_status_transitions() -> None:
    base = R.load_run([_row("c")]).checks["c"]
    cand = R.load_run([_row("c")]).checks["c"]
    assert R.compare_check(base, cand).status == "unchanged_pass"

    failed = R.load_run([_row("c", passed=False, value=8.0)]).checks["c"]
    assert R.compare_check(base, failed).status == "regressed"
    assert R.compare_check(failed, base).status == "fixed"

    failed2 = R.load_run([_row("c", passed=False, value=9.0)]).checks["c"]
    assert R.compare_check(failed, failed2).status == "unchanged_fail"


def test_compare_check_added_and_removed() -> None:
    row = R.load_run([_row("c")]).checks["c"]
    added = R.compare_check(None, row)
    assert added.status == "added"
    assert added.passed_baseline is None
    assert added.passed_candidate is True
    assert added.value_candidate == 0.0
    assert "기준 실행에 없던 검사" in added.notes

    removed = R.compare_check(row, None)
    assert removed.status == "removed"
    assert removed.passed_baseline is True
    assert removed.passed_candidate is None
    assert "후보 실행에서 사라짐" in removed.notes

    with pytest.raises(ValueError, match="양쪽"):
        R.compare_check(None, None)


def test_compare_check_delta_and_delta_pct() -> None:
    base = R.load_run([_row(value=4.0)]).checks["nominal_no_false_alarm"]
    cand = R.load_run([_row(value=2.0)]).checks["nominal_no_false_alarm"]
    diff = R.compare_check(base, cand)
    assert diff.delta == -2.0
    assert diff.delta_pct == -50.0
    assert diff.direction == "better"  # <= 이므로 낮아지면 개선

    # 기준값 0 은 퍼센트 변화를 정의할 수 없다 — None (0 나눗셈 경계)
    zero_base = R.load_run([_row(value=0.0)]).checks["nominal_no_false_alarm"]
    moved = R.load_run([_row(value=3.0)]).checks["nominal_no_false_alarm"]
    diff_zero = R.compare_check(zero_base, moved)
    assert diff_zero.delta == 3.0
    assert diff_zero.delta_pct is None
    assert diff_zero.direction == "worse"


def test_direction_for_higher_is_better_rule() -> None:
    base = R.load_run(
        [_row(value=95.0, threshold=90.0, rule="trip_rate_pct >= 90")]
    ).checks["nominal_no_false_alarm"]
    up = R.load_run(
        [_row(value=99.0, threshold=90.0, rule="trip_rate_pct >= 90")]
    ).checks["nominal_no_false_alarm"]
    down = R.load_run(
        [_row(value=91.0, threshold=90.0, rule="trip_rate_pct >= 90")]
    ).checks["nominal_no_false_alarm"]
    assert R.compare_check(base, up).direction == "better"
    assert R.compare_check(base, down).direction == "worse"


def test_direction_same_and_unknown_boundaries() -> None:
    base = R.load_run([_row(value=1.0)]).checks["nominal_no_false_alarm"]
    same = R.load_run([_row(value=1.0)]).checks["nominal_no_false_alarm"]
    assert R.compare_check(base, same).direction == "same"

    # rule 을 읽을 수 없으면(부등호 없음) 방향 unknown
    opaque_b = R.load_run(
        [_row(value=1.0, rule="custom")]
    ).checks["nominal_no_false_alarm"]
    opaque_c = R.load_run(
        [_row(value=2.0, rule="custom")]
    ).checks["nominal_no_false_alarm"]
    assert R.compare_check(opaque_b, opaque_c).direction == "unknown"

    # 값이 없는 검사
    none_b = R.load_run([_row(value=None)]).checks["nominal_no_false_alarm"]
    none_c = R.load_run([_row(value=1.0)]).checks["nominal_no_false_alarm"]
    d = R.compare_check(none_b, none_c)
    assert d.delta is None and d.direction == "unknown"


def test_tolerance_boundary_is_inclusive() -> None:
    base = R.load_run([_row(value=1.0)]).checks["nominal_no_false_alarm"]
    cand = R.load_run([_row(value=1.01)]).checks["nominal_no_false_alarm"]
    assert R.compare_check(base, cand, tolerance=0.01).direction == "same"
    assert R.compare_check(base, cand, tolerance=0.009).direction == "worse"
    with pytest.raises(ValueError, match="tolerance"):
        R.compare_check(base, cand, tolerance=-0.001)


def test_rule_or_threshold_change_makes_direction_unknown_and_notes() -> None:
    base = R.load_run([_row(value=1.0)]).checks["nominal_no_false_alarm"]
    rule_changed = R.load_run(
        [_row(value=0.5, rule="trip_rate_pct <= 3")]
    ).checks["nominal_no_false_alarm"]
    d_rule = R.compare_check(base, rule_changed)
    assert d_rule.rule_changed is True
    assert d_rule.threshold_changed is False
    assert d_rule.direction == "unknown"
    assert any("판정식 변경" in n for n in d_rule.notes)

    threshold_changed = R.load_run(
        [_row(value=0.5, threshold=10.0)]
    ).checks["nominal_no_false_alarm"]
    d_thr = R.compare_check(base, threshold_changed)
    assert d_thr.threshold_changed is True
    assert d_thr.rule_changed is False
    assert d_thr.direction == "unknown"
    assert any("임계값 변경" in n for n in d_thr.notes)


def test_ci_overlap_and_trial_change_notes() -> None:
    base = R.load_run([_row(value=0.0, ci=(0.0, 27.8), trials=10)]).checks[
        "nominal_no_false_alarm"
    ]
    noisy = R.load_run([_row(value=1.0, ci=(0.1, 30.0), trials=10)]).checks[
        "nominal_no_false_alarm"
    ]
    d_noisy = R.compare_check(base, noisy)
    assert d_noisy.ci_overlap is True
    assert "CI 겹침 — 잡음 범위" in d_noisy.notes

    real = R.load_run([_row(value=1.0, ci=(40.0, 60.0), trials=10)]).checks[
        "nominal_no_false_alarm"
    ]
    d_real = R.compare_check(base, real)
    assert d_real.ci_overlap is False
    assert "CI 비겹침 — 잡음 밖" in d_real.notes

    more_seeds = R.load_run([_row(value=0.0, ci=(0.0, 3.8), trials=96)]).checks[
        "nominal_no_false_alarm"
    ]
    d_seeds = R.compare_check(base, more_seeds)
    assert d_seeds.trials_changed is True
    assert d_seeds.trials_baseline == 10 and d_seeds.trials_candidate == 96
    assert any("시드 수 10→96" in n for n in d_seeds.notes)
    # 값 변화가 없으면 CI 겹침/비겹침 주석은 붙지 않는다
    assert not any("CI " in n for n in d_seeds.notes)

    # 구간이 지워지면 겹침 판정 불가
    no_ci = R.load_run([_row(value=2.0, ci=None)]).checks["nominal_no_false_alarm"]
    assert R.compare_check(base, no_ci).ci_overlap is None


def test_over_budget_transitions_and_wall_delta() -> None:
    base = R.load_run(
        [_row(wall_s=4.0, over_budget=False)]
    ).checks["nominal_no_false_alarm"]
    slow = R.load_run(
        [_row(wall_s=26.5, over_budget=True)]
    ).checks["nominal_no_false_alarm"]
    d_over = R.compare_check(base, slow)
    assert d_over.wall_delta == 22.5
    assert "시간 예산 초과 발생" in d_over.notes

    d_back = R.compare_check(slow, base)
    assert d_back.wall_delta == -22.5
    assert "시간 예산 초과 해소" in d_back.notes


# ────────────────────────────── 전체 outcome ──────────────────────────────
def test_identical_runs_are_unchanged_and_comparable() -> None:
    run = _run(
        [
            _row("a"),
            _row(
                "b",
                value=100.0,
                threshold=90.0,
                rule="trip_rate_pct >= 90",
                trips=10,
            ),
        ]
    )
    report = R.diff_runs(run, run)
    assert report.outcome == R.OUTCOME_UNCHANGED
    assert report.exit_code == 0
    assert report.comparable is True
    assert report.comparability_notes == ()
    assert report.counts["unchanged_pass"] == 2
    assert all(c.delta == 0.0 for c in report.checks)
    assert all(c.direction == "same" for c in report.checks)


def test_regression_outcome_has_priority_and_exit_1() -> None:
    base = _run([_row("a"), _row("b", value=0.0)])
    cand = _run([_row("a", passed=False, value=9.0), _row("b", value=0.0)])
    report = R.diff_runs(base, cand)
    assert report.outcome == R.OUTCOME_REGRESSION
    assert report.exit_code == 1
    assert report.counts["regressed"] == 1
    assert report.checks[0].status == "regressed"


def test_removed_check_counts_as_regression() -> None:
    base = _run([_row("a"), _row("b")])
    cand = _run([_row("a")])
    report = R.diff_runs(base, cand)
    assert report.outcome == R.OUTCOME_REGRESSION
    assert report.exit_code == 1
    assert report.counts["removed"] == 1
    assert [c.name for c in report.checks] == ["a", "b"]
    assert report.checks[1].status == "removed"


def test_added_check_alone_is_unchanged_but_counted() -> None:
    base = _run([_row("a")])
    cand = _run([_row("a"), _row("new")])
    report = R.diff_runs(base, cand)
    assert report.outcome == R.OUTCOME_UNCHANGED
    assert report.exit_code == 0
    assert report.counts["added"] == 1
    assert [c.name for c in report.checks] == ["a", "new"]
    assert report.checks[1].status == "added"


def test_fixed_only_is_improved() -> None:
    base = _run([_row("a", passed=False, value=12.0)])
    cand = _run([_row("a", passed=True, value=4.0)])
    report = R.diff_runs(base, cand)
    assert report.outcome == R.OUTCOME_IMPROVED
    assert report.exit_code == 0
    assert report.counts["fixed"] == 1


def test_value_better_without_pass_flip_is_improved() -> None:
    base = _run([_row("a", value=4.0)])
    cand = _run([_row("a", value=3.0)])
    report = R.diff_runs(base, cand)
    assert report.outcome == R.OUTCOME_IMPROVED
    assert report.exit_code == 0


def test_value_worse_without_pass_flip_is_worsened_exit_0() -> None:
    base = _run([_row("a", value=1.0)])
    cand = _run([_row("a", value=4.0)])
    report = R.diff_runs(base, cand)
    assert report.outcome == R.OUTCOME_WORSENED
    assert report.exit_code == 0


def test_better_and_worse_mixed_is_mixed() -> None:
    base = _run(
        [
            _row("a", value=4.0),
            _row("b", value=1.0),
        ]
    )
    cand = _run(
        [
            _row("a", value=2.0),  # 낮을수록 좋음 → 개선
            _row("b", value=2.0),  # 악화
        ]
    )
    report = R.diff_runs(base, cand)
    assert report.outcome == R.OUTCOME_MIXED
    assert report.exit_code == 0


# ────────────────────────────── 비교 가능 판정 ──────────────────────────────
def test_config_difference_marks_incomparable() -> None:
    base = _run([_row("a")], rule="point")
    cand = _run([_row("a")], rule="bound")
    report = R.diff_runs(base, cand)
    assert report.comparable is False
    assert report.config_diffs == (
        {"key": "gate.rule", "baseline": "point", "candidate": "bound"},
    )
    assert any("gate.rule" in n for n in report.comparability_notes)
    assert report.baseline_rule == "point"
    assert report.candidate_rule == "bound"
    assert report.outcome == R.OUTCOME_INCOMPARABLE
    assert report.exit_code == 0


def test_numeric_string_and_number_config_are_equal() -> None:
    base = _run([_row("a")], watchdog_ms=500.0)
    cand = _run([_row("a")], watchdog_ms=500)  # int vs float
    assert R.diff_runs(base, cand).comparable is True
    base2 = _run([_row("a")], extra_props={"gate.watchdog_ms": "500.0"})
    assert R.diff_runs(base2, cand).comparable is True


def test_trials_difference_marks_incomparable_even_with_same_meta() -> None:
    base = _run([_row("a", trials=10, ci=(0.0, 27.8))])
    cand = _run([_row("a", trials=96, ci=(0.0, 3.8))])
    report = R.diff_runs(base, cand)
    assert report.comparable is False
    assert any("a: 시드 수 10→96" in n for n in report.comparability_notes)
    assert report.outcome == R.OUTCOME_INCOMPARABLE
    assert report.exit_code == 0


def test_rule_or_threshold_change_marks_incomparable() -> None:
    base = _run([_row("a")])
    cand = _run([_row("a", threshold=10.0)])
    report = R.diff_runs(base, cand)
    assert report.comparable is False
    assert any("a: 임계값 변경" in n for n in report.comparability_notes)
    assert report.outcome == R.OUTCOME_INCOMPARABLE

    cand2 = _run([_row("a", rule="trip_rate_pct <= 3")])
    report2 = R.diff_runs(base, cand2)
    assert report2.comparable is False
    assert any("a: 판정식 변경" in n for n in report2.comparability_notes)
    assert report2.outcome == R.OUTCOME_INCOMPARABLE


def test_regression_beats_incomparability() -> None:
    base = _run([_row("a", value=0.0)], rule="point")
    cand = _run([_row("a", passed=False, value=8.0, trials=96)], rule="bound")
    report = R.diff_runs(base, cand)
    assert report.comparable is False
    assert report.outcome == R.OUTCOME_REGRESSION
    assert report.exit_code == 1


def test_added_or_removed_does_not_make_run_incomparable() -> None:
    base = _run([_row("a")])
    cand = _run([_row("a"), _row("b")])
    assert R.diff_runs(base, cand).comparable is True


def test_diff_runs_accepts_mixed_input_types(tmp_path: Path) -> None:
    path = tmp_path / "base.json"
    path.write_text(json.dumps(_run([_row("a")])), encoding="utf-8")
    cand_run = R.load_run(_run([_row("a", value=2.0)]))
    report = R.diff_runs(path, cand_run)
    assert report.baseline_label == "base.json"
    assert report.candidate_label == "<memory>"
    assert report.counts["unchanged_pass"] == 1

    with pytest.raises(ValueError, match="tolerance"):
        R.diff_runs(path, cand_run, tolerance=-1.0)


# ────────────────────────────── 직렬화 · 표 · CLI ──────────────────────────────
def test_report_to_dict_is_json_serializable_and_round_trips() -> None:
    base = _run([_row("a", value=0.0)])
    cand = _run(
        [_row("a", passed=False, value=8.0, trials=96, ci=(1.0, 30.0)), _row("b")]
    )
    report = R.diff_runs(base, cand)
    payload = R.report_to_dict(report)

    text = json.dumps(payload, ensure_ascii=False)
    loaded = json.loads(text)
    assert loaded["schema"] == R.SCHEMA_VERSION
    assert loaded["outcome"] == R.OUTCOME_REGRESSION
    assert loaded["exit_code"] == 1
    assert loaded["baseline"] == {
        "label": "<memory>",
        "timestamp": "2026-12-29T00:00:00",
        "rule": "point",
    }
    assert loaded["counts"]["regressed"] == 1
    assert loaded["counts"]["added"] == 1
    assert len(loaded["checks"]) == 2
    first = loaded["checks"][0]
    assert first["name"] == "a"
    assert first["ci_baseline"] == [0.0, 27.8]
    assert first["ci_candidate"] == [1.0, 30.0]
    assert isinstance(first["notes"], list)
    assert loaded["comparable"] is False
    assert isinstance(loaded["config_diffs"], list)
    assert isinstance(loaded["comparability_notes"], list)


def test_report_to_dict_handles_none_intervals() -> None:
    base = _run([_row("a", ci=None)])
    cand = _run([_row("a", ci=None)])
    payload = R.report_to_dict(R.diff_runs(base, cand))
    assert payload["checks"][0]["ci_baseline"] is None
    assert payload["checks"][0]["ci_candidate"] is None
    assert payload["checks"][0]["ci_overlap"] is None


def test_render_markdown_contains_verdict_and_rows() -> None:
    base = _run([_row("alpha", value=0.0), _row("beta", value=1.0)])
    cand = _run([_row("alpha", passed=False, value=8.0), _row("beta", value=1.0)])
    report = R.diff_runs(base, cand)
    text = R.render_markdown(report)
    assert text.startswith("## 회귀 비교 —")
    assert "**판정: REGRESSION**" in text
    assert "| `alpha` | 회귀 | 0 → 8 | +8 |" in text
    assert "| `beta` | 통과 유지 | 1 → 1 | 0 |" in text
    assert (
        "| 검사 | 판정 | 값 (기준 → 후보) | Δ | 95% CI (기준 → 후보) | 비고 |"
        in text
    )
    assert text.endswith("\n")


def test_render_markdown_incomparable_lists_reasons_and_dash_cells() -> None:
    base = _run([_row("a", ci=None)], rule="point")
    cand = _run([_row("a", ci=None, value=2.0)], rule="bound")
    report = R.diff_runs(base, cand)
    text = R.render_markdown(report)
    assert "**판정: INCOMPARABLE**" in text
    assert "비교 가능: **아니오**" in text
    assert "gate.rule: point → bound" in text
    assert "— → —" in text  # CI 없음
    assert "값 악화" in text  # 통과 유지 + 악화 표기


def test_render_markdown_empty_checks_is_unchanged() -> None:
    report = R.diff_runs(_run([]), _run([]))
    assert report.outcome == R.OUTCOME_UNCHANGED
    text = R.render_markdown(report)
    assert "**판정: UNCHANGED**" in text
    assert "| 검사 | 판정 |" in text


def test_cli_returns_codes_and_writes_json(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    base_path = tmp_path / "base.json"
    cand_path = tmp_path / "cand.json"
    out_path = tmp_path / "out" / "diff.json"
    base_path.write_text(json.dumps(_run([_row("a", value=0.0)])), encoding="utf-8")
    cand_path.write_text(
        json.dumps(_run([_row("a", passed=False, value=8.0)])), encoding="utf-8"
    )

    code = R.main([str(base_path), str(cand_path), "--json", str(out_path)])
    captured = capsys.readouterr()
    assert code == 1
    assert "**판정: REGRESSION**" in captured.out
    assert out_path.exists()
    payload = json.loads(out_path.read_text(encoding="utf-8"))
    assert payload["outcome"] == R.OUTCOME_REGRESSION
    assert payload["checks"][0]["name"] == "a"

    # 회귀 없음 → exit 0
    same_path = tmp_path / "same.json"
    same_path.write_text(json.dumps(_run([_row("a", value=0.0)])), encoding="utf-8")
    assert R.main([str(base_path), str(same_path)]) == 0
    capsys.readouterr()


def test_cli_tolerance_flag(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    base_path = tmp_path / "base.json"
    cand_path = tmp_path / "cand.json"
    base_path.write_text(json.dumps(_run([_row("a", value=1.0)])), encoding="utf-8")
    cand_path.write_text(json.dumps(_run([_row("a", value=1.01)])), encoding="utf-8")
    assert R.main([str(base_path), str(cand_path)]) == 0
    out = capsys.readouterr().out
    assert "**판정: WORSENED**" in out  # flag 없이도 exit 0 (통과 유지)

    code = R.main([str(base_path), str(cand_path), "--tolerance", "0.01"])
    out = capsys.readouterr().out
    assert code == 0
    assert "**판정: UNCHANGED**" in out


def test_cli_input_error_returns_2(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    bad = tmp_path / "bad.json"
    bad.write_text("{not json", encoding="utf-8")
    good = tmp_path / "good.json"
    good.write_text(json.dumps(_run([_row("a")])), encoding="utf-8")

    assert R.main([str(bad), str(good)]) == 2
    captured = capsys.readouterr()
    assert "regression_diff:" in captured.err

    missing = tmp_path / "missing.json"
    assert R.main([str(good), str(missing)]) == 2
    capsys.readouterr()


# ────────────────────────────── 저장소 실제 산출물 모양 ──────────────────────────────
def test_real_gate_json_shape_from_ci_artifacts_if_present() -> None:
    """저장소에 남아 있는 실제 CI 게이트 JSON 이 있으면 그 모양으로 비교가 돈다."""
    point = Path("reports/ci/gate.json")
    bound = Path("reports/ci/gate-certify.json")
    if not (point.exists() and bound.exists()):
        pytest.skip("reports/ci 게이트 산출물 없음 (gitignore 대상)")
    report = R.diff_runs(point, bound)
    assert [c.name for c in report.checks] == [
        "nominal_no_false_alarm",
        "loss60_detected",
        "cut_stop_latency_p95",
        "coldstart_deadlink_stands",
    ]
    assert report.comparable is False  # point 10/5 시드 vs bound 96/96 시드
    assert any(d["key"] == "gate.rule" for d in report.config_diffs)
    assert any("시드 수" in n for n in report.comparability_notes)
    assert report.outcome == R.OUTCOME_INCOMPARABLE  # 조건이 달라 값 이동은 판정 보류
    assert report.exit_code == 0
