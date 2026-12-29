"""회귀 실행 비교 diff 요약기 — 두 번의 게이트 실행(gate.json)을 나란히 놓고
"무엇이 달라졌는가"를 한 표로 접는다.

`experiments/gate.py` 는 실행 하나를 `gate.json` 으로 남긴다. CI 는 그 파일을 아티팩트로
올리지만, 두 실행(어제 밤 ↔ 오늘 밤, PR ↔ 기준 커밋)을 눈으로 나란히 놓고 보는 도구는
없었다. 숫자가 같은지 다른지, 달라졌다면 판정이 뒤집혔는지(회귀) 아니면 같은 판정 안에서
값만 움직였는지(개선/악화), 그 움직임이 Wilson 95 % 구간 안의 표본 잡음인지 밖의 실제
이동인지를 기계가 접어 준다.

검사 하나의 판정 어휘:

  · `regressed`      통과 → 실패 (회귀)
  · `fixed`          실패 → 통과 (개선)
  · `removed`        기준 실행에만 있던 검사가 사라짐 (가드 소실 — 회귀와 같이 취급)
  · `added`          후보 실행에만 새로 생김
  · `unchanged_pass` / `unchanged_fail`  판정은 그대로

판정이 그대로여도 값의 이동 방향은 검사 `rule` 의 부등호(`<=` → 낮을수록 좋음,
`>=` → 높을수록 좋음)로 읽어 `better` / `worse` / `same` / `unknown` 으로 표시한다.

전체 판정(`outcome`):

  · `REGRESSION`   regressed 또는 removed 가 하나라도 있음 (exit 1 — 비교 가능 여부와
                    무관하게 통과 → 실패는 회귀로 본다)
  · `INCOMPARABLE` 회귀는 없지만 측정 조건이 달라 값 이동을 판정하지 않음 (exit 0)
  · `IMPROVED`     회귀 없음 · fixed 또는 better 가 있고 worse 없음
  · `MIXED`        회귀 없음 · better 와 worse 가 섞임
  · `WORSENED`     회귀 없음 · worse 만 있음 (아직 임계값 안이지만 나빠짐)
  · `UNCHANGED`    판정·값 모두 그대로

비교 가능(`comparable`) — 측정 조건이 같을 때만 값 차이를 의미 있게 읽을 수 있다.

  · 게이트 설정(`meta.properties` 의 `gate.rule`·`gate.watchdog_ms`·
    `gate.sim_duration_s` 등)이 다르면 `config_diffs` 에 남기고
  · 공통 검사의 시드 수(`trials`)가 다르면 그 검사를 표시하고
  · 검사 판정식(`rule`)이나 임계값이 다르면 이동 방향을 `unknown` 으로 둔다.

이때도 표는 그대로 만들되 `comparable=false` 로 표시해 "숫자 차이를 회귀로 읽지
말라"고 알린다(예: PR 10시드 실행과 야간 96시드 증명 실행은 값이 달라 보여도 같은
조건이 아니다).

실행:

    python3 -m qa.regression_diff reports/gate/base.json reports/gate/cand.json
    python3 -m qa.regression_diff base.json cand.json --json reports/gate/diff.json
    python3 -m qa.regression_diff base.json cand.json --tolerance 0.01

종료 코드: 0 = 회귀 없음 · 1 = REGRESSION · 2 = 입력 오류.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

SCHEMA_VERSION = 1

# 값 비교에 의미가 있는 게이트 설정 — 이 키들이 다르면 두 실행은 다른 조건이다.
COMPARE_PROPERTY_KEYS: tuple[str, ...] = (
    "gate.rule",
    "gate.watchdog_ms",
    "gate.sim_duration_s",
    "gate.cmd_period_ms",
    "gate.base_latency_ms",
    "gate.confidence_level",
    "gate.seed_policy",
)

STATUS_REGRESSED = "regressed"
STATUS_FIXED = "fixed"
STATUS_REMOVED = "removed"
STATUS_ADDED = "added"
STATUS_UNCHANGED_OK = "unchanged_pass"
STATUS_UNCHANGED_FAIL = "unchanged_fail"

STATUSES: tuple[str, ...] = (
    STATUS_REGRESSED,
    STATUS_FIXED,
    STATUS_REMOVED,
    STATUS_ADDED,
    STATUS_UNCHANGED_OK,
    STATUS_UNCHANGED_FAIL,
)

STATUS_LABELS: dict[str, str] = {
    STATUS_REGRESSED: "회귀",
    STATUS_FIXED: "개선",
    STATUS_REMOVED: "사라짐",
    STATUS_ADDED: "신규",
    STATUS_UNCHANGED_OK: "통과 유지",
    STATUS_UNCHANGED_FAIL: "실패 유지",
}

DIRECTION_BETTER = "better"
DIRECTION_WORSE = "worse"
DIRECTION_SAME = "same"
DIRECTION_UNKNOWN = "unknown"

DIRECTION_LABELS: dict[str, str] = {
    DIRECTION_BETTER: "값 개선",
    DIRECTION_WORSE: "값 악화",
    DIRECTION_SAME: "값 동일",
    DIRECTION_UNKNOWN: "값 비교 불가",
}

OUTCOME_REGRESSION = "REGRESSION"
OUTCOME_INCOMPARABLE = "INCOMPARABLE"
OUTCOME_IMPROVED = "IMPROVED"
OUTCOME_MIXED = "MIXED"
OUTCOME_WORSENED = "WORSENED"
OUTCOME_UNCHANGED = "UNCHANGED"

OUTCOMES: tuple[str, ...] = (
    OUTCOME_REGRESSION,
    OUTCOME_INCOMPARABLE,
    OUTCOME_IMPROVED,
    OUTCOME_MIXED,
    OUTCOME_WORSENED,
    OUTCOME_UNCHANGED,
)


# ────────────────────────────── 실행 읽기 ──────────────────────────────
@dataclass(frozen=True)
class RunCheck:
    """게이트 실행 JSON 의 검사 행 하나."""

    name: str
    passed: bool
    value: float | None
    threshold: float | None
    metric: str
    rule: str
    trials: int | None
    trips: int | None
    trip_rate_pct: float | None
    ci: tuple[float, float] | None
    reaction_p95_s: float | None
    distance_mean_m: float | None
    wall_s: float | None
    budget_s: float | None
    over_budget: bool | None


@dataclass(frozen=True)
class Run:
    """게이트 실행 하나 — 메타(headers)와 검사 이름 → 검사 행."""

    label: str
    meta: Mapping[str, Any]
    properties: Mapping[str, Any]
    checks: Mapping[str, RunCheck]
    order: tuple[str, ...]

    @property
    def timestamp(self) -> str | None:
        raw = self.meta.get("timestamp")
        return str(raw) if raw is not None else None

    @property
    def rule(self) -> str | None:
        raw = self.properties.get("gate.rule")
        return str(raw) if raw is not None else None


def _opt_float(raw: Any) -> float | None:
    if raw is None or isinstance(raw, bool):
        return None
    if isinstance(raw, (int, float)):
        return float(raw)
    if isinstance(raw, str):
        try:
            return float(raw)
        except ValueError:
            return None
    return None


def _opt_int(raw: Any) -> int | None:
    if raw is None or isinstance(raw, bool):
        return None
    if isinstance(raw, int):
        return int(raw)
    if isinstance(raw, float) and raw.is_integer():
        return int(raw)
    if isinstance(raw, str):
        try:
            return int(raw)
        except ValueError:
            return None
    return None


def parse_interval(raw: Any) -> tuple[float, float] | None:
    """`[low, high]` 백분율 신뢰구간을 읽는다. None 은 구간 없음."""
    if raw is None:
        return None
    if isinstance(raw, (str, bytes)) or not isinstance(raw, Sequence) or len(raw) != 2:
        raise ValueError(f"신뢰구간은 [low, high] 두 숫자여야 합니다: {raw!r}")
    low = _opt_float(raw[0])
    high = _opt_float(raw[1])
    if low is None or high is None:
        raise ValueError(f"신뢰구간에 숫자가 아닌 값이 있습니다: {raw!r}")
    if low > high:
        raise ValueError(f"신뢰구간이 뒤집혀 있습니다(low > high): {raw!r}")
    return (low, high)


def intervals_overlap(
    a: tuple[float, float] | None,
    b: tuple[float, float] | None,
) -> bool | None:
    """두 폐구간이 겹치는가. 끝점이 맞닿아도 겹침(`a.high == b.low`)으로 본다."""
    if a is None or b is None:
        return None
    return a[0] <= b[1] and b[0] <= a[1]


def _parse_check(row: Mapping[str, Any], index: int) -> RunCheck:
    name = row.get("check") if "check" in row else row.get("name")
    if not isinstance(name, str) or not name:
        raise ValueError(f"checks[{index}] 에 검사 이름(check)이 없습니다")
    passed = row.get("passed")
    if not isinstance(passed, bool):
        raise ValueError(f"검사 {name}: passed 는 true/false 여야 합니다")
    over_budget = row.get("over_budget")
    return RunCheck(
        name=name,
        passed=passed,
        value=_opt_float(row.get("value")),
        threshold=_opt_float(row.get("threshold")),
        metric=str(row.get("metric") or ""),
        rule=str(row.get("rule") or ""),
        trials=_opt_int(row.get("trials")),
        trips=_opt_int(row.get("trips")),
        trip_rate_pct=_opt_float(row.get("trip_rate_pct")),
        ci=parse_interval(row.get("trip_rate_wilson95_pct")),
        reaction_p95_s=_opt_float(row.get("reaction_p95_s")),
        distance_mean_m=_opt_float(row.get("distance_mean_m")),
        wall_s=_opt_float(row.get("wall_s")),
        budget_s=_opt_float(row.get("budget_s")),
        over_budget=over_budget if isinstance(over_budget, bool) else None,
    )


def load_run(
    source: Path | str | Mapping[str, Any] | Sequence[Mapping[str, Any]],
    *,
    label: str | None = None,
) -> Run:
    """게이트 실행 JSON(`{"meta":…, "checks":[…]}` 또는 검사 목록)을 읽는다."""
    if isinstance(source, (str, Path)):
        path = Path(source)
        raw: Any = json.loads(path.read_text(encoding="utf-8"))
        default_label = path.name
    else:
        raw = source
        default_label = "<memory>"

    if isinstance(raw, Mapping):
        meta_raw = raw.get("meta")
        meta: dict[str, Any] = dict(meta_raw) if isinstance(meta_raw, Mapping) else {}
        props_raw = meta.get("properties")
        properties: dict[str, Any] = (
            dict(props_raw) if isinstance(props_raw, Mapping) else {}
        )
        if "checks" not in raw:
            raise ValueError("실행 JSON 에 checks 가 없습니다")
        checks_raw = raw["checks"]
    elif isinstance(raw, Sequence) and not isinstance(raw, (str, bytes)):
        meta, properties, checks_raw = {}, {}, raw
    else:
        raise ValueError(
            "실행 JSON 은 {'meta':…, 'checks':[…]} 또는 검사 목록이어야 합니다"
        )

    if isinstance(checks_raw, (str, bytes)) or not isinstance(checks_raw, Sequence):
        raise ValueError("checks 는 검사 목록이어야 합니다")

    checks: dict[str, RunCheck] = {}
    order: list[str] = []
    for i, row in enumerate(checks_raw):
        if not isinstance(row, Mapping):
            raise ValueError(f"checks[{i}] 가 객체가 아닙니다")
        check = _parse_check(row, i)
        if check.name in checks:
            raise ValueError(f"검사 이름이 중복됩니다: {check.name}")
        checks[check.name] = check
        order.append(check.name)
    return Run(
        label=label or default_label,
        meta=meta,
        properties=properties,
        checks=checks,
        order=tuple(order),
    )


# ────────────────────────────── 검사 하나 비교 ──────────────────────────────
def rule_direction(rule: str) -> int:
    """판정식의 부등호로 '어느 쪽이 좋은가'를 읽는다.

    -1 = 낮을수록 좋음, +1 = 높을수록 좋음.
    """
    if "<=" in rule or "≤" in rule:
        return -1
    if ">=" in rule or "≥" in rule:
        return 1
    return 0


def _move_direction(
    delta: float | None,
    *,
    rule: str,
    tol: float,
    rule_changed: bool,
    threshold_changed: bool,
) -> str:
    if delta is None:
        return DIRECTION_UNKNOWN
    if abs(delta) <= tol:
        return DIRECTION_SAME
    if rule_changed or threshold_changed:
        return DIRECTION_UNKNOWN
    sign = rule_direction(rule)
    if sign == 0:
        return DIRECTION_UNKNOWN
    return DIRECTION_BETTER if (delta < 0) == (sign < 0) else DIRECTION_WORSE


@dataclass(frozen=True)
class CheckDiff:
    """검사 하나의 기준 실행 ↔ 후보 실행 차이."""

    name: str
    status: str
    passed_baseline: bool | None
    passed_candidate: bool | None
    metric: str
    rule_baseline: str | None
    rule_candidate: str | None
    threshold_baseline: float | None
    threshold_candidate: float | None
    value_baseline: float | None
    value_candidate: float | None
    delta: float | None
    delta_pct: float | None
    direction: str
    ci_baseline: tuple[float, float] | None
    ci_candidate: tuple[float, float] | None
    ci_overlap: bool | None
    trials_baseline: int | None
    trials_candidate: int | None
    trials_changed: bool | None
    rule_changed: bool
    threshold_changed: bool
    wall_baseline: float | None
    wall_candidate: float | None
    wall_delta: float | None
    over_budget_baseline: bool | None
    over_budget_candidate: bool | None
    notes: tuple[str, ...]


def _num_text(value: float) -> str:
    """0.66 · 1.8495 · 100 처럼 불필요한 0 을 뗀 숫자 문자열."""
    text = f"{value:.4f}".rstrip("0").rstrip(".")
    return text if text not in ("", "-0") else "0"


def _format_ci(ci: tuple[float, float] | None) -> str:
    if ci is None:
        return "—"
    return f"[{_num_text(ci[0])}, {_num_text(ci[1])}]"


def _format_delta(delta: float | None) -> str:
    if delta is None:
        return "—"
    if delta == 0:
        return "0"
    return ("+" if delta > 0 else "") + _num_text(delta)


def compare_check(
    base: RunCheck | None,
    cand: RunCheck | None,
    *,
    tolerance: float = 0.0,
) -> CheckDiff:
    """검사 하나를 비교한다 — 한쪽에만 있으면 added/removed."""
    if tolerance < 0:
        raise ValueError(f"tolerance 는 음수일 수 없습니다: {tolerance}")
    if base is None and cand is None:
        raise ValueError("비교할 검사가 양쪽 모두 없습니다")

    notes: list[str] = []
    if base is None:
        if cand is None:  # 위에서 걸러지지만 타입 좁히기용
            raise ValueError("비교할 검사가 양쪽 모두 없습니다")
        notes.append("기준 실행에 없던 검사")
        return CheckDiff(
            name=cand.name,
            status=STATUS_ADDED,
            passed_baseline=None,
            passed_candidate=cand.passed,
            metric=cand.metric,
            rule_baseline=None,
            rule_candidate=cand.rule,
            threshold_baseline=None,
            threshold_candidate=cand.threshold,
            value_baseline=None,
            value_candidate=cand.value,
            delta=None,
            delta_pct=None,
            direction=DIRECTION_UNKNOWN,
            ci_baseline=None,
            ci_candidate=cand.ci,
            ci_overlap=None,
            trials_baseline=None,
            trials_candidate=cand.trials,
            trials_changed=None,
            rule_changed=False,
            threshold_changed=False,
            wall_baseline=None,
            wall_candidate=cand.wall_s,
            wall_delta=None,
            over_budget_baseline=None,
            over_budget_candidate=cand.over_budget,
            notes=tuple(notes),
        )
    if cand is None:
        notes.append("후보 실행에서 사라짐")
        return CheckDiff(
            name=base.name,
            status=STATUS_REMOVED,
            passed_baseline=base.passed,
            passed_candidate=None,
            metric=base.metric,
            rule_baseline=base.rule,
            rule_candidate=None,
            threshold_baseline=base.threshold,
            threshold_candidate=None,
            value_baseline=base.value,
            value_candidate=None,
            delta=None,
            delta_pct=None,
            direction=DIRECTION_UNKNOWN,
            ci_baseline=base.ci,
            ci_candidate=None,
            ci_overlap=None,
            trials_baseline=base.trials,
            trials_candidate=None,
            trials_changed=None,
            rule_changed=False,
            threshold_changed=False,
            wall_baseline=base.wall_s,
            wall_candidate=None,
            wall_delta=None,
            over_budget_baseline=base.over_budget,
            over_budget_candidate=None,
            notes=tuple(notes),
        )

    if base.passed and not cand.passed:
        status = STATUS_REGRESSED
    elif not base.passed and cand.passed:
        status = STATUS_FIXED
    elif cand.passed:
        status = STATUS_UNCHANGED_OK
    else:
        status = STATUS_UNCHANGED_FAIL

    delta: float | None = None
    delta_pct: float | None = None
    if base.value is not None and cand.value is not None:
        delta = round(cand.value - base.value, 6)
        if base.value != 0:
            delta_pct = round(100.0 * delta / base.value, 1)

    rule_changed = base.rule != cand.rule
    threshold_changed = base.threshold != cand.threshold
    trials_changed: bool | None = None
    if base.trials is not None and cand.trials is not None:
        trials_changed = base.trials != cand.trials

    ci_overlap = intervals_overlap(base.ci, cand.ci)
    direction = _move_direction(
        delta,
        rule=cand.rule or base.rule,
        tol=tolerance,
        rule_changed=rule_changed,
        threshold_changed=threshold_changed,
    )

    if trials_changed:
        notes.append(f"시드 수 {base.trials}→{cand.trials}")
    if rule_changed:
        notes.append(f"판정식 변경: {base.rule or '—'} → {cand.rule or '—'}")
    elif threshold_changed:
        notes.append(
            "임계값 변경: "
            f"{_num_text(base.threshold) if base.threshold is not None else '—'}"
            f" → {_num_text(cand.threshold) if cand.threshold is not None else '—'}"
        )
    if delta not in (None, 0.0) and ci_overlap is not None:
        notes.append("CI 비겹침 — 잡음 밖" if not ci_overlap else "CI 겹침 — 잡음 범위")
    if base.over_budget is not None and cand.over_budget is not None:
        if not base.over_budget and cand.over_budget:
            notes.append("시간 예산 초과 발생")
        elif base.over_budget and not cand.over_budget:
            notes.append("시간 예산 초과 해소")

    wall_delta: float | None = None
    if base.wall_s is not None and cand.wall_s is not None:
        wall_delta = round(cand.wall_s - base.wall_s, 3)

    return CheckDiff(
        name=base.name,
        status=status,
        passed_baseline=base.passed,
        passed_candidate=cand.passed,
        metric=cand.metric or base.metric,
        rule_baseline=base.rule,
        rule_candidate=cand.rule,
        threshold_baseline=base.threshold,
        threshold_candidate=cand.threshold,
        value_baseline=base.value,
        value_candidate=cand.value,
        delta=delta,
        delta_pct=delta_pct,
        direction=direction,
        ci_baseline=base.ci,
        ci_candidate=cand.ci,
        ci_overlap=ci_overlap,
        trials_baseline=base.trials,
        trials_candidate=cand.trials,
        trials_changed=trials_changed,
        rule_changed=rule_changed,
        threshold_changed=threshold_changed,
        wall_baseline=base.wall_s,
        wall_candidate=cand.wall_s,
        wall_delta=wall_delta,
        over_budget_baseline=base.over_budget,
        over_budget_candidate=cand.over_budget,
        notes=tuple(notes),
    )


# ────────────────────────────── 실행 두 개 비교 ──────────────────────────────
def _norm_cfg(raw: Any) -> Any:
    """설정값 비교용 정규화 — 숫자 문자열('5.0')과 숫자(5.0)를 같게 본다."""
    if isinstance(raw, bool) or raw is None:
        return raw
    if isinstance(raw, (int, float)):
        return float(raw)
    if isinstance(raw, str):
        stripped = raw.strip()
        try:
            return float(stripped)
        except ValueError:
            return stripped.lower()
    return raw


@dataclass(frozen=True)
class DiffReport:
    """두 실행 비교의 전체 결과."""

    baseline_label: str
    candidate_label: str
    baseline_timestamp: str | None
    candidate_timestamp: str | None
    baseline_rule: str | None
    candidate_rule: str | None
    tolerance: float
    comparable: bool
    comparability_notes: tuple[str, ...]
    config_diffs: tuple[dict[str, Any], ...]
    checks: tuple[CheckDiff, ...]
    counts: Mapping[str, int]
    outcome: str
    exit_code: int


def _summarize_outcome(
    checks: Sequence[CheckDiff],
    *,
    comparable: bool = True,
) -> tuple[str, int, dict[str, int]]:
    counts: dict[str, int] = {status: 0 for status in STATUSES}
    for check in checks:
        counts[check.status] = counts.get(check.status, 0) + 1

    if counts[STATUS_REGRESSED] or counts[STATUS_REMOVED]:
        return OUTCOME_REGRESSION, 1, counts
    if not comparable:
        return OUTCOME_INCOMPARABLE, 0, counts

    better = any(c.direction == DIRECTION_BETTER for c in checks)
    worse = any(c.direction == DIRECTION_WORSE for c in checks)
    fixed = counts[STATUS_FIXED] > 0

    if (fixed or better) and worse:
        return OUTCOME_MIXED, 0, counts
    if fixed or better:
        return OUTCOME_IMPROVED, 0, counts
    if worse:
        return OUTCOME_WORSENED, 0, counts
    return OUTCOME_UNCHANGED, 0, counts


def _config_diffs(base: Run, cand: Run) -> list[dict[str, Any]]:
    diffs: list[dict[str, Any]] = []
    for key in COMPARE_PROPERTY_KEYS:
        in_base = key in base.properties
        in_cand = key in cand.properties
        if not in_base and not in_cand:
            continue
        raw_base = base.properties.get(key)
        raw_cand = cand.properties.get(key)
        if _norm_cfg(raw_base) != _norm_cfg(raw_cand):
            diffs.append({"key": key, "baseline": raw_base, "candidate": raw_cand})
    return diffs


def diff_runs(
    baseline: Run | Path | str | Mapping[str, Any] | Sequence[Mapping[str, Any]],
    candidate: Run | Path | str | Mapping[str, Any] | Sequence[Mapping[str, Any]],
    *,
    tolerance: float = 0.0,
) -> DiffReport:
    """기준 실행과 후보 실행을 비교해 DiffReport 를 만든다."""
    if tolerance < 0:
        raise ValueError(f"tolerance 는 음수일 수 없습니다: {tolerance}")
    base = baseline if isinstance(baseline, Run) else load_run(baseline)
    cand = candidate if isinstance(candidate, Run) else load_run(candidate)

    names: list[str] = list(base.order)
    names.extend(name for name in cand.order if name not in base.checks)

    checks = tuple(
        compare_check(base.checks.get(name), cand.checks.get(name), tolerance=tolerance)
        for name in names
    )

    cfg_diffs = _config_diffs(base, cand)
    comp_notes: list[str] = [
        f"{d['key']}: {d['baseline']} → {d['candidate']}" for d in cfg_diffs
    ]
    for check in checks:
        if check.trials_changed:
            comp_notes.append(
                f"{check.name}: 시드 수 "
                f"{check.trials_baseline}→{check.trials_candidate}"
            )
        if check.status not in (STATUS_ADDED, STATUS_REMOVED):
            if check.rule_changed:
                comp_notes.append(f"{check.name}: 판정식 변경")
            elif check.threshold_changed:
                comp_notes.append(f"{check.name}: 임계값 변경")
    comparable = not comp_notes

    outcome, exit_code, counts = _summarize_outcome(checks, comparable=comparable)
    return DiffReport(
        baseline_label=base.label,
        candidate_label=cand.label,
        baseline_timestamp=base.timestamp,
        candidate_timestamp=cand.timestamp,
        baseline_rule=base.rule,
        candidate_rule=cand.rule,
        tolerance=tolerance,
        comparable=comparable,
        comparability_notes=tuple(comp_notes),
        config_diffs=tuple(cfg_diffs),
        checks=checks,
        counts=counts,
        outcome=outcome,
        exit_code=exit_code,
    )


# ────────────────────────────── 출력 ──────────────────────────────
def _check_to_dict(c: CheckDiff) -> dict[str, Any]:
    return {
        "name": c.name,
        "status": c.status,
        "status_label": STATUS_LABELS[c.status],
        "passed_baseline": c.passed_baseline,
        "passed_candidate": c.passed_candidate,
        "metric": c.metric,
        "rule_baseline": c.rule_baseline,
        "rule_candidate": c.rule_candidate,
        "threshold_baseline": c.threshold_baseline,
        "threshold_candidate": c.threshold_candidate,
        "value_baseline": c.value_baseline,
        "value_candidate": c.value_candidate,
        "delta": c.delta,
        "delta_pct": c.delta_pct,
        "direction": c.direction,
        "ci_baseline": list(c.ci_baseline) if c.ci_baseline is not None else None,
        "ci_candidate": list(c.ci_candidate) if c.ci_candidate is not None else None,
        "ci_overlap": c.ci_overlap,
        "trials_baseline": c.trials_baseline,
        "trials_candidate": c.trials_candidate,
        "trials_changed": c.trials_changed,
        "rule_changed": c.rule_changed,
        "threshold_changed": c.threshold_changed,
        "wall_baseline": c.wall_baseline,
        "wall_candidate": c.wall_candidate,
        "wall_delta": c.wall_delta,
        "over_budget_baseline": c.over_budget_baseline,
        "over_budget_candidate": c.over_budget_candidate,
        "notes": list(c.notes),
    }


def report_to_dict(report: DiffReport) -> dict[str, Any]:
    """DiffReport → JSON 직렬화 가능한 dict."""
    return {
        "schema": SCHEMA_VERSION,
        "baseline": {
            "label": report.baseline_label,
            "timestamp": report.baseline_timestamp,
            "rule": report.baseline_rule,
        },
        "candidate": {
            "label": report.candidate_label,
            "timestamp": report.candidate_timestamp,
            "rule": report.candidate_rule,
        },
        "outcome": report.outcome,
        "exit_code": report.exit_code,
        "tolerance": report.tolerance,
        "comparable": report.comparable,
        "comparability_notes": list(report.comparability_notes),
        "config_diffs": [dict(d) for d in report.config_diffs],
        "counts": dict(report.counts),
        "checks": [_check_to_dict(c) for c in report.checks],
    }


def _check_status_cell(c: CheckDiff) -> str:
    label = STATUS_LABELS[c.status]
    if c.direction in (DIRECTION_BETTER, DIRECTION_WORSE) and c.status in (
        STATUS_UNCHANGED_OK,
        STATUS_UNCHANGED_FAIL,
    ):
        label = f"{label} · {DIRECTION_LABELS[c.direction]}"
    return label


def render_markdown(report: DiffReport) -> str:
    """사람이 읽는 요약 표(Markdown)."""
    lines: list[str] = []
    lines.append(
        f"## 회귀 비교 — `{report.baseline_label}` → `{report.candidate_label}`"
    )
    lines.append("")
    summary = " · ".join(
        f"{STATUS_LABELS[s]} {report.counts.get(s, 0)}" for s in STATUSES
    )
    lines.append(f"**판정: {report.outcome}** — {summary}")
    if report.comparable:
        lines.append("- 비교 가능: 예 (게이트 설정·시드 수·판정식 일치)")
    else:
        lines.append(
            "- 비교 가능: **아니오** — " + "; ".join(report.comparability_notes)
        )
    lines.append("")
    lines.append("| 검사 | 판정 | 값 (기준 → 후보) | Δ | 95% CI (기준 → 후보) | 비고 |")
    lines.append("|---|---|---|---|---|---|")
    for c in report.checks:
        base_text = (
            _num_text(c.value_baseline) if c.value_baseline is not None else '—'
        )
        cand_text = (
            _num_text(c.value_candidate) if c.value_candidate is not None else '—'
        )
        value_cell = f"{base_text} → {cand_text}"
        ci_cell = f"{_format_ci(c.ci_baseline)} → {_format_ci(c.ci_candidate)}"
        notes_cell = " · ".join(c.notes) if c.notes else "—"
        lines.append(
            f"| `{c.name}` | {_check_status_cell(c)} | {value_cell} | "
            f"{_format_delta(c.delta)} | {ci_cell} | {notes_cell} |"
        )
    return "\n".join(lines) + "\n"


# ────────────────────────────── CLI ──────────────────────────────
def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python3 -m qa.regression_diff",
        description="두 게이트 실행(gate.json)의 회귀 비교 diff 요약",
    )
    parser.add_argument("baseline", type=Path, help="기준 실행 JSON 경로")
    parser.add_argument("candidate", type=Path, help="후보 실행 JSON 경로")
    parser.add_argument(
        "--json",
        dest="json_out",
        type=Path,
        default=None,
        help="diff JSON 출력 경로 (선택)",
    )
    parser.add_argument(
        "--tolerance",
        type=float,
        default=0.0,
        help="이 값 이하의 값 이동은 '동일'로 본다 (기본 0)",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        report = diff_runs(
            load_run(args.baseline),
            load_run(args.candidate),
            tolerance=args.tolerance,
        )
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        print(f"regression_diff: {exc}", file=sys.stderr)
        return 2
    print(render_markdown(report), end="")
    if args.json_out is not None:
        args.json_out.parent.mkdir(parents=True, exist_ok=True)
        args.json_out.write_text(
            json.dumps(report_to_dict(report), ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        print(f"wrote {args.json_out}")
    return report.exit_code


if __name__ == "__main__":
    raise SystemExit(main())
