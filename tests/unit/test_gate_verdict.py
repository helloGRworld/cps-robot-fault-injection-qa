"""16편 — 한 기준표·한 판정 함수(`experiments/gate_verdict.py`)의 판정 산술을 고정한다.

시뮬레이션은 돌리지 않는다(실측 시드 기록은 `experiments/verdict_audit.py --record` 가 한다).
여기서 지키는 것은 **판정 도구 자체**다 — Wilson 경계, 세 값(PROVEN/REFUTED/UNDECIDED) 전이,
모드별 종료 코드, 시드 블록 중첩, 승격 규칙, 그리고 기존 규칙과의 모순 비교.
"""

from __future__ import annotations

import json
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

from experiments import gate, gate_verdict as gv, verdict_audit as va


def _rows(
    n: int,
    hits: int,
    *,
    reaction_hit: float = 1.0,
    reaction_ok: float = 0.5,
    dist_hit: float = 1.0,
) -> list[dict]:
    return [
        {
            "seed": i,
            "watchdog_trips": 1 if i < hits else 0,
            "stop_reaction_s": reaction_hit if i < hits else reaction_ok,
            "distance_m": dist_hit if i < hits else 0.0,
            "gap_max_ms": 100.0,
        }
        for i in range(n)
    ]


# ────────────────────────────── 기준표 ──────────────────────────────
def test_policy_has_the_four_checks_with_expected_thresholds() -> None:
    pol = gv.load_policy()
    assert set(pol) == {
        "nominal_no_false_alarm",
        "loss60_detected",
        "cut_stop_latency_p95",
        "coldstart_deadlink_stands",
    }
    assert (
        pol["nominal_no_false_alarm"].op,
        pol["nominal_no_false_alarm"].threshold,
    ) == ("<=", 5.0)
    assert (pol["loss60_detected"].op, pol["loss60_detected"].threshold) == (">=", 90.0)
    assert pol["cut_stop_latency_p95"].metric_threshold == 0.75
    assert pol["cut_stop_latency_p95"].threshold == 5.0  # 위반율 예산 = 1 - p95
    assert pol["coldstart_deadlink_stands"].threshold == 0.01
    assert pol["coldstart_deadlink_stands"].kind == "zero"


def test_policy_seed_blocks_are_nested_pr_prefix_of_night() -> None:
    for spec in gv.load_policy().values():
        assert spec.nested, spec.cid
        assert spec.seed_block(spec.night_seeds)[: spec.pr_seeds] == spec.seed_block(
            spec.pr_seeds
        )
        assert spec.seed_block(spec.escalate_to)[: spec.pr_seeds] == spec.seed_block(
            spec.pr_seeds
        )
        assert spec.seed_block(spec.night_seeds)[: spec.escalate_to] == spec.seed_block(
            spec.escalate_to
        )


def test_policy_thresholds_and_seed_origins_match_gate_build() -> None:
    pol = gv.load_policy()
    legacy = {c.cid: c for c in gate.build_gate("certify", "bound")}
    for cid, spec in pol.items():
        check = legacy[cid]
        assert check.seed0 == spec.seed0, cid
        if check.metric == "trip_rate_pct":
            assert (check.op, check.threshold) == (spec.op, spec.threshold), cid
        elif check.metric == "reaction_p95_s":
            assert check.threshold == spec.metric_threshold, cid
        else:
            assert check.threshold == spec.threshold, cid


def test_unified_build_reads_seed_counts_from_the_policy() -> None:
    pol = gv.load_policy()
    pr = {c.cid: c for c in gate.build_gate(1.0, "unified", "pr")}
    night = {c.cid: c for c in gate.build_gate("certify", "unified", "nightly")}
    for cid, spec in pol.items():
        assert pr[cid].seeds == spec.pr_seeds
        assert night[cid].seeds == spec.night_seeds
        assert pr[cid].rule == "unified" and pr[cid].mode == "pr"
        assert night[cid].rule == "unified" and night[cid].mode == "nightly"
    assert sum(c.seeds for c in night.values()) == 338  # 96 + 96 + 73 + 73


def test_night_needs_73_seeds_for_the_two_checks_that_used_to_be_point_estimates() -> (
    None
):
    pol = gv.load_policy()
    assert pol["cut_stop_latency_p95"].night_seeds == 73
    assert pol["coldstart_deadlink_stands"].night_seeds == 73
    for cid in ("cut_stop_latency_p95", "coldstart_deadlink_stands"):
        assert (
            gv.judge(pol[cid], _rows(20, 0)).state == gv.UNDECIDED
        )  # 0/20 상한 16.1 % > 5 %
        assert (
            gv.judge(pol[cid], _rows(73, 0)).state == gv.PROVEN
        )  # 0/73 상한 5.0 % == 예산


# ────────────────────────────── Wilson 과 세 값 경계 ──────────────────────────────
def test_wilson_interval_is_shared_with_gate_and_keeps_its_properties() -> None:
    for k, n in ((0, 10), (1, 96), (95, 96), (5, 5), (0, 0), (7, 20)):
        assert gv.wilson_interval(k, n) == gate.wilson_interval(k, n)
    lo, hi = gv.wilson_interval(0, 73)
    assert (lo, hi) == (0.0, 5.0)  # 0/73 — 예산 5 % 를 막 통과하는 최소 표본
    assert gv.wilson_interval(0, 72)[1] == 5.1


@pytest.mark.parametrize(
    ("hits", "trials", "op", "threshold", "expected"),
    [
        (0, 10, "<=", 5.0, gv.UNDECIDED),  # 점추정 0 % 지만 상한 27.8 % — 미결
        (1, 10, "<=", 5.0, gv.UNDECIDED),  # 1/10 = 10 % 지만 구간이 기준을 가로지름
        (2, 10, "<=", 5.0, gv.REFUTED),  # 2/10 하한 5.7 % > 5 %
        (0, 73, "<=", 5.0, gv.PROVEN),  # 0/73 상한 5.0 %
        (0, 96, "<=", 5.0, gv.PROVEN),
        (1, 96, "<=", 5.0, gv.UNDECIDED),  # 1/96 상한 5.7 % > 5 %
        (5, 5, ">=", 90.0, gv.UNDECIDED),  # 5/5 하한 56.6 % — 작은 표본은 증명 못 함
        (3, 5, ">=", 90.0, gv.REFUTED),  # 3/5 상한 88.2 % < 90 %
        (4, 5, ">=", 90.0, gv.UNDECIDED),  # 4/5 = 80 % 지만 반증할 만큼은 아님
        (95, 96, ">=", 90.0, gv.PROVEN),  # 하한 94.3 %
        (93, 96, ">=", 90.0, gv.PROVEN),  # 하한 91.2 %
        (92, 96, ">=", 90.0, gv.UNDECIDED),  # 하한 89.8 %
        (3, 96, ">=", 90.0, gv.REFUTED),
        (0, 20, "<=", 5.0, gv.UNDECIDED),
        (1, 73, "<=", 5.0, gv.UNDECIDED),
        (3, 20, "<=", 5.0, gv.REFUTED),  # 3/20 하한 5.2 % > 5 %
    ],
)
def test_judge_rate_three_valued_boundaries(
    hits, trials, op, threshold, expected
) -> None:
    assert gv.judge_rate(hits, trials, op, threshold).state == expected


def test_judge_rate_without_trials_is_undecided_not_proven() -> None:
    res = gv.judge_rate(0, 0, "<=", 5.0)
    assert res.state == gv.UNDECIDED and res.low_pct == 0.0 and res.high_pct == 100.0


def test_zero_kind_refutes_on_any_violation_and_proves_only_at_enough_clean_seeds() -> (
    None
):
    assert gv.judge_zero(0, 20).state == gv.UNDECIDED
    assert gv.judge_zero(0, 73).state == gv.PROVEN
    assert gv.judge_zero(1, 73).state == gv.REFUTED  # 한 건이면 그 자리에서 반증
    assert gv.judge_zero(1, 1000).state == gv.REFUTED  # 표본이 커도 0건 허용은 반증


def test_zero_proven_requires_the_wilson_upper_at_the_budget() -> None:
    assert gv.judge_zero(0, 72).state == gv.UNDECIDED
    assert gv.judge_zero(0, 73, budget_pct=5.0).state == gv.PROVEN
    assert gv.judge_zero(0, 73, budget_pct=4.9).state == gv.UNDECIDED


# ────────────────────────────── 관측과 판정 ──────────────────────────────
def test_observe_maps_each_event_to_a_binary_hit() -> None:
    pol = gv.load_policy()
    assert gv.observe(pol["nominal_no_false_alarm"], {"watchdog_trips": 1}) == 1
    assert gv.observe(pol["nominal_no_false_alarm"], {"watchdog_trips": 0}) == 0
    assert gv.observe(pol["cut_stop_latency_p95"], {"stop_reaction_s": 0.76}) == 1
    assert gv.observe(pol["cut_stop_latency_p95"], {"stop_reaction_s": 0.75}) == 0
    assert (
        gv.observe(pol["cut_stop_latency_p95"], {"stop_reaction_s": None}) == 1
    )  # 반응 없음 = 위반
    assert gv.observe(pol["coldstart_deadlink_stands"], {"distance_m": 0.011}) == 1
    assert gv.observe(pol["coldstart_deadlink_stands"], {"distance_m": 0.01}) == 0


def test_judge_on_rows_matches_the_measured_real_block_shapes() -> None:
    pol = gv.load_policy()
    assert gv.judge(pol["nominal_no_false_alarm"], _rows(96, 0)).state == gv.PROVEN
    assert gv.judge(pol["loss60_detected"], _rows(96, 95)).state == gv.PROVEN
    assert gv.judge(pol["cut_stop_latency_p95"], _rows(73, 0)).state == gv.PROVEN
    assert gv.judge(pol["coldstart_deadlink_stands"], _rows(73, 0)).state == gv.PROVEN
    # 시드 2035 한 건이 감지에서 빠진 실제 모양: 95/96
    rows = _rows(96, 96)
    rows[35]["watchdog_trips"] = 0
    assert gv.judge(pol["loss60_detected"], rows).hits == 95


# ────────────────────────────── 모드별 판정과 종료 코드 ──────────────────────────────
def _res(state: str) -> gv.VerdictResult:
    return gv.VerdictResult(state, 0, 10, 0.0, 0.0, 10.0, "rate <= 5", "rate")


def test_pr_mode_blocks_only_refuted_and_calls_undecided_provisional() -> None:
    assert gv.summarize({"a": _res(gv.UNDECIDED)}, "pr")["outcome"] == "PROVISIONAL"
    assert gv.summarize({"a": _res(gv.UNDECIDED)}, "pr")["exit_code"] == 0
    assert gv.summarize({"a": _res(gv.PROVEN)}, "pr")["outcome"] == "PROVEN"
    blocked = gv.summarize({"a": _res(gv.PROVEN), "b": _res(gv.REFUTED)}, "pr")
    assert (
        blocked["outcome"] == "BLOCKED"
        and blocked["exit_code"] == 1
        and blocked["green"] is False
    )


def test_night_mode_requires_proof_and_gives_undecided_exit_2() -> None:
    assert gv.summarize({"a": _res(gv.PROVEN)}, "nightly")["outcome"] == "CERTIFIED"
    unproven = gv.summarize({"a": _res(gv.PROVEN), "b": _res(gv.UNDECIDED)}, "nightly")
    assert (
        unproven["outcome"] == "UNPROVEN"
        and unproven["exit_code"] == 2
        and unproven["green"] is False
    )
    refuted = gv.summarize({"a": _res(gv.REFUTED), "b": _res(gv.UNDECIDED)}, "nightly")
    assert (
        refuted["outcome"] == "REFUTED" and refuted["exit_code"] == 1
    )  # 반증이 미결보다 우선


def test_legacy_outcomes_map_into_the_same_three_words() -> None:
    assert gv.map_legacy_outcome("PASS") == gv.PROVEN
    assert gv.map_legacy_outcome("PASS_ABSORBED") == gv.PROVEN
    assert gv.map_legacy_outcome("FLAKY") == gv.UNDECIDED
    assert gv.map_legacy_outcome("REGRESSION") == gv.REFUTED
    assert gv.map_legacy_outcome("EXPIRED") == gv.REFUTED
    with pytest.raises(ValueError):
        gv.map_legacy_outcome("SOMETHING_NEW")


# ────────────────────────────── 시드 승격 ──────────────────────────────
def test_no_escalation_when_the_point_estimate_is_inside_the_threshold() -> None:
    spec = gv.load_policy()["loss60_detected"]
    esc = gv.escalate_pr(spec, _rows(20, 20))  # 5/5 = 100 % — 점추정 안쪽
    assert (
        esc.escalated is False
        and esc.final_n == 5
        and esc.reason == "point_back_inside"
    )


def test_escalation_expands_the_prefix_when_the_point_fails_but_the_interval_straddles() -> (
    None
):
    spec = gv.load_policy()["loss60_detected"]
    rows = _rows(20, 20)
    rows[4]["watchdog_trips"] = 0  # 첫 5시드 4/5 = 80 % — 점추정 빨강, 구간은 미결
    assert gv.judge(spec, rows[:5]).state == gv.UNDECIDED
    esc = gv.escalate_pr(spec, rows)
    assert esc.escalated is True
    assert (
        esc.start_n == 5 and esc.final_n == 10
    )  # 10개째에 9/10 = 90 % 로 점추정이 돌아온다
    assert esc.state == gv.UNDECIDED and esc.reason == "point_back_inside"
    assert [s[0] for s in esc.steps] == [5, 6, 7, 8, 9, 10]
    assert esc.steps[0][2] == 80.0 and esc.steps[-1][2] == 90.0


def test_escalation_stops_when_the_verdict_resolves_to_refuted() -> None:
    spec = gv.load_policy()["nominal_no_false_alarm"]
    rows = _rows(20, 0)
    for i in range(10):
        rows[i]["watchdog_trips"] = 1  # 10/10 오탐 → 하한 > 5 % → 즉시 반증
    esc = gv.escalate_pr(spec, rows)
    assert esc.final_n == 10 and esc.state == gv.REFUTED and esc.reason == "resolved"


def test_escalation_stops_at_the_budget_cap() -> None:
    spec = gv.load_policy()["nominal_no_false_alarm"]  # pr 10 → escalate_to 20
    rows = _rows(30, 0)
    rows[0]["watchdog_trips"] = 1  # 1/10 = 10 % 점추정 밖, 1/20 = 5 %
    esc = gv.escalate_pr(spec, rows[:10] + _rows(20, 0))
    assert esc.final_n <= spec.escalate_to
    assert esc.state == gv.UNDECIDED


# ────────────────────────────── 기존 규칙과의 비교 ──────────────────────────────
def test_old_point_rule_and_unified_rule_differ_on_the_same_four_of_five_window() -> (
    None
):
    spec = gv.load_policy()["loss60_detected"]
    rows = _rows(5, 5)
    rows[4]["watchdog_trips"] = 0  # 4/5 = 80 %
    assert (
        va.old_pr_passed(spec, rows) is False
    )  # 기존 낮 문: 점추정 80 % < 90 % → 빨강
    assert gv.judge(spec, rows).state == gv.UNDECIDED  # 통일: 반증 아님 → 미결
    full = rows + _rows(91, 91)  # 이어서 91개가 모두 감지되면 95/96
    assert va.old_night_passed(spec, full) is True
    assert gv.judge(spec, full).state == gv.PROVEN


def test_disagreement_band_counts_the_point_pass_but_unproven_k_values() -> None:
    pol = gv.load_policy()
    nominal = va.disagreement_band(pol["nominal_no_false_alarm"])
    assert nominal["point_pass_bound_fail_k"] == [
        1,
        2,
        3,
        4,
    ]  # 1..4/96: 점추정 ≤5 %, 상한 >5 %
    assert nominal["first_proven_k"] == 0
    detect = va.disagreement_band(pol["loss60_detected"])
    assert detect["first_proven_k"] == 93
    assert detect["point_pass_bound_fail_k"] == [87, 88, 89, 90, 91, 92]
    assert detect["point_fail_bound_pass_k"] == []  # bound 가 point 보다 엄격


def test_disagreement_band_for_zero_kind_is_empty() -> None:
    band = va.disagreement_band(gv.load_policy()["coldstart_deadlink_stands"])
    assert band["point_pass_bound_fail_k"] == [] and band["first_proven_k"] == 0


def test_window_scan_counts_old_point_red_windows_from_a_single_miss() -> None:
    spec = gv.load_policy()["loss60_detected"]
    rows = _rows(96, 96)
    rows[35]["watchdog_trips"] = 0  # 시드 2035 하나만 빠짐
    scan = va.window_scan(spec, rows, window=5)
    assert scan["windows"] == 92
    assert scan["old_pr_red_windows"] == 5  # 이 시드를 포함하는 창 5개
    assert scan["old_pr_red_window_starts"] == [2031, 2032, 2033, 2034, 2035]
    assert scan["new_refuted_windows"] == 0  # 1건 빠진 4/5 는 반증이 아니다


def test_prefix_trajectory_flips_when_the_bound_crosses_the_threshold() -> None:
    spec = gv.load_policy()["loss60_detected"]
    rows = _rows(96, 96)
    rows[35]["watchdog_trips"] = 0
    flips = va.prefix_trajectory(spec, rows)
    states = [(f["n"], f["state"]) for f in flips]
    assert states[0] == (1, gv.UNDECIDED)
    assert (35, gv.PROVEN) in states  # 35/35 하한 90.1 %
    assert (36, gv.UNDECIDED) in states  # 36번째 시드 2035 가 빠져 35/36
    assert states[-1] == (53, gv.PROVEN)  # 52/53 하한 90.1 %


def test_two_stage_proves_the_old_rule_contradiction_and_shrinks_it_under_unified() -> (
    None
):
    spec = gv.load_policy()["loss60_detected"]
    old = va.two_stage(spec, 0.95)
    new = va.two_stage(spec, 0.95)
    assert old == new
    # 기존: 낮 점추정 빨강 22.6 % · 모순(낮 빨강 & 밤 초록) 3.4 %
    assert old["old_pr_red"] == pytest.approx(0.2262, abs=0.002)
    assert old["old_contradiction"] == pytest.approx(0.0339, abs=0.002)
    # 통일: 낮 반증 2.3 % · 모순 0.12 %
    assert old["new_pr_refuted"] == pytest.approx(0.0226, abs=0.002)
    assert old["new_contradiction"] == pytest.approx(0.0012, abs=0.0005)
    assert new["new_contradiction"] < old["old_contradiction"] / 10


def test_two_stage_nominal_has_no_old_contradiction_because_blocks_are_nested() -> None:
    spec = gv.load_policy()["nominal_no_false_alarm"]
    row = va.two_stage(spec, 0.02)  # 정상 코드(오탐 2 %)
    assert row["old_contradiction"] == 0.0
    assert row["old_pr_red"] == pytest.approx(0.1829, abs=0.002)  # 기존 낮 빨강 18.3 %
    assert row["new_pr_refuted"] == pytest.approx(0.0162, abs=0.002)  # 통일 반증 1.6 %


# ────────────────────────────── gate.py 통합 ──────────────────────────────
def test_gate_unified_ok_reads_the_mode() -> None:
    spec = gv.load_policy()["loss60_detected"]
    c = gate.Check(
        cid="loss60_detected",
        scenario="hold",
        loss_pct=60.0,
        jitter_ms=200.0,
        seeds=5,
        seed0=2000,
        metric="trip_rate_pct",
        op=">=",
        threshold=90.0,
        budget_s=15.0,
        why="단위",
        cases=_rows(5, 4),
        elapsed_s=0.1,
        rule="unified",
        mode="pr",
    )
    assert c.ok("unified") is True  # PR: 미결은 통과(PROVISIONAL)
    c.mode = "nightly"
    assert c.ok("unified") is False  # 밤: 미결은 UNPROVEN → 통과 못 함
    c.cases = _rows(5, 2)
    assert c.ok("unified") is False and c.verdict_result().state == gv.REFUTED


def test_gate_check_verdict_reduces_quantile_and_max_to_rate_events() -> None:
    lat = gate.Check(
        cid="cut_stop_latency_p95",
        scenario="cut",
        loss_pct=10.0,
        jitter_ms=200.0,
        seeds=73,
        seed0=3000,
        metric="reaction_p95_s",
        op="<=",
        threshold=0.75,
        budget_s=15.0,
        why="단위",
        cases=_rows(73, 0),
        elapsed_s=0.1,
        rule="unified",
        mode="nightly",
    )
    assert lat.verdict_result().state == gv.PROVEN
    assert lat.verdict_result().trials == 73 and lat.verdict_result().hits == 0
    cold = gate.Check(
        cid="coldstart_deadlink_stands",
        scenario="hold",
        loss_pct=100.0,
        jitter_ms=0.0,
        seeds=73,
        seed0=4000,
        metric="distance_max_m",
        op="<=",
        threshold=0.01,
        budget_s=15.0,
        why="단위",
        cases=_rows(73, 1),
        elapsed_s=0.1,
        rule="unified",
        mode="nightly",
    )
    assert cold.verdict_result().state == gv.REFUTED


def test_gate_unified_junit_carries_the_verdict_and_unproven_failure_type(
    tmp_path: Path,
) -> None:
    c = gate.Check(
        cid="unit",
        scenario="hold",
        loss_pct=0.0,
        jitter_ms=0.0,
        seeds=10,
        seed0=0,
        metric="trip_rate_pct",
        op="<=",
        threshold=5.0,
        budget_s=1.0,
        why="단위",
        cases=_rows(10, 0),
        elapsed_s=0.1,
        rule="unified",
        mode="nightly",
    )
    out = tmp_path / "gate.xml"
    gate.write_junit(
        [c],
        out,
        {
            "suite_name": "robot-qa-gate",
            "hostname": "unit",
            "timestamp": "2026-12-18T08:00:00",
            "watchdog_ms": 500.0,
            "properties": {"gate.rule": "unified", "gate.mode": "nightly"},
        },
    )
    suite = ET.parse(out).getroot().find("testsuite")
    props = {p.get("name"): p.get("value") for p in suite.iter("property")}
    assert props["check.unit.verdict"] == "UNDECIDED"
    assert (
        props["check.unit.verdict_low_pct"] == "0.0"
        and props["check.unit.verdict_high_pct"] == "27.8"
    )
    case = suite.find("testcase")
    assert "verdict UNDECIDED" in case.get("name")
    failure = case.find("failure")
    assert failure is not None and failure.get("type") == "Unproven"


def test_gate_unified_pr_junit_passes_undecided_without_failure(tmp_path: Path) -> None:
    c = gate.Check(
        cid="unit",
        scenario="hold",
        loss_pct=0.0,
        jitter_ms=0.0,
        seeds=10,
        seed0=0,
        metric="trip_rate_pct",
        op="<=",
        threshold=5.0,
        budget_s=1.0,
        why="단위",
        cases=_rows(10, 0),
        elapsed_s=0.1,
        rule="unified",
        mode="pr",
    )
    out = tmp_path / "gate.xml"
    gate.write_junit(
        [c],
        out,
        {
            "suite_name": "robot-qa-gate",
            "hostname": "unit",
            "timestamp": "2026-12-18T08:00:00",
            "watchdog_ms": 500.0,
            "properties": {"gate.rule": "unified", "gate.mode": "pr"},
        },
    )
    suite = ET.parse(out).getroot().find("testsuite")
    assert suite.get("failures") == "0"
    assert suite.find("testcase").find("failure") is None


def test_gate_unified_pr_exit_code_is_1_only_on_refuted(tmp_path: Path) -> None:
    # nominal 10시드 중 2개 오탐(20 %) → 하한 5.7 % > 5 % → 반증 → exit 1
    rows = _rows(10, 2)
    spec = gv.load_policy()["nominal_no_false_alarm"]
    assert gv.judge(spec, rows).state == gv.REFUTED
    summary = gv.summarize({spec.cid: gv.judge(spec, rows)}, "pr")
    assert summary["exit_code"] == 1 and summary["outcome"] == "BLOCKED"


def test_audit_json_shape_is_stable_for_charts() -> None:
    """감사 결과 JSON 의 키가 차트 스크립트의 계약이다 — 키가 사라지면 차트가 조용히 빈다."""
    audit_src = Path(va.__file__).read_text(encoding="utf-8")
    for key in (
        '"day"',
        '"night"',
        '"checks"',
        '"old_rules_today"',
        '"two_stage"',
        '"escalation_demo"',
        '"window_scan"',
        '"disagreement_band"',
        '"resolution"',
    ):
        assert key in audit_src
    pol = gv.load_policy()
    raw = json.loads((Path(gv.POLICY_PATH)).read_text(encoding="utf-8"))
    assert raw["confidence"] == 0.95 and raw["interval"] == "wilson"
    assert set(raw["modes"]) == {"pr", "nightly"}
    assert all(spec.nested for spec in pol.values())
