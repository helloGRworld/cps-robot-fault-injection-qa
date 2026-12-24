#!/usr/bin/env python3
"""정적 분석 게이트 결과 JSON → 표준 JUnit XML 변환기 — 정적 분석 QA #8.

``reports/static-analysis/`` 에 남는 정적 분석 게이트 결과 JSON 5종을 CI 가
바로 읽는 표준 JUnit XML(``testsuites``/``testsuite``/``testcase``/``failure``/
``skipped``) 하나로 접는다. 게이트를 다시 돌리지 않고 이미 나온 JSON만 읽는
경량 리포터다.

  · ``ratchet.json``            → 도구별 래칫 + 합계 게이트
  · ``bucket-budget.json``      → 버킷(critical_security·type_bug·style)별 예산 게이트
  · ``suppression-ledger.json`` → 대장 항목(SUP-…)별 대조 + 위반별 테스트케이스
  · ``mutation-compare.json``   → Python 뮤턴트별 4사분면 판정 + 행렬 계약
  · ``c-mutation-compare.json`` → C 뮤턴트별 4사분면 판정 + 행렬 계약

리포트 JSON 이 없으면 그 스위트는 테스트케이스 1개를 ``skipped`` 로 남긴다
(리포터 자체는 비차단 — 게이트 판정은 각 게이트의 종료 코드가 하고, 이 도구의
종료 코드는 산출물을 쓰지 못했을 때만 2 다).

    python3 experiments/static_analysis/static_junit.py \\
        --reports reports/static-analysis \\
        --out reports/static-analysis/static-analysis-junit.xml
"""

from __future__ import annotations

import argparse
import json
import sys
import xml.etree.ElementTree as ET
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
DEFAULT_REPORTS = ROOT / "reports" / "static-analysis"
DEFAULT_OUT = DEFAULT_REPORTS / "static-analysis-junit.xml"
SUITE_PREFIX = "static-analysis"

# 스위트 이름 → 결과 JSON 파일 이름(이 순서대로 XML 에 싣는다).
REPORT_FILES: tuple[tuple[str, str], ...] = (
    ("ratchet", "ratchet.json"),
    ("bucket-budget", "bucket-budget.json"),
    ("suppression-ledger", "suppression-ledger.json"),
    ("mutation-compare", "mutation-compare.json"),
    ("c-mutation-compare", "c-mutation-compare.json"),
)


@dataclass
class Case:
    """JUnit ``<testcase>`` 하나 — 통과 · 실패 · 건너뜀 중 하나."""

    name: str
    ok: bool = True
    skipped: bool = False
    message: str = ""
    detail: str = ""
    system_out: str = ""


@dataclass
class Suite:
    """JUnit ``<testsuite>`` 하나 — 같은 classname 으로 묶이는 테스트케이스들."""

    name: str
    cases: list[Case] = field(default_factory=list)
    time: float = 0.0
    timestamp: str = ""


# ── 값 다듬기 헬퍼 ────────────────────────────────────────────────────────────
def _as_dict(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _as_list(value: Any) -> list[Any]:
    return value if isinstance(value, list) else []


def _as_float(value: Any) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return 0.0


def _fmt_violation(item: Any) -> str:
    """버킷 위반·경고 dict 하나를 한 줄 문장으로 접는다."""
    if not isinstance(item, dict):
        return str(item)
    kind = str(item.get("kind", "violation"))
    rest = ", ".join(
        f"{key}={item[key]}"
        for key in sorted(item)
        if key in {"bucket", "item", "cap", "target", "current", "baseline", "delta", "gap"}
    )
    return f"{kind}({rest})" if rest else kind


# ── 스위트별 테스트케이스 생성 ────────────────────────────────────────────────
def ratchet_cases(payload: dict[str, Any]) -> list[Case]:
    """``ratchet.json`` → 도구별 래칫 케이스 + 합계 게이트 케이스."""
    current_tools = _as_dict(payload.get("current_tools"))
    baseline_tools = _as_dict(payload.get("baseline_tools"))
    regressions = [r for r in _as_list(payload.get("regressions")) if isinstance(r, dict)]
    total_regressions = [
        r for r in _as_list(payload.get("total_regressions")) if isinstance(r, dict)
    ]
    improvements = [
        r for r in _as_list(payload.get("improvements")) if isinstance(r, dict)
    ]
    tools = sorted(set(current_tools) | set(baseline_tools))
    cases: list[Case] = []
    if not tools:
        cases.append(Case(
            name="ratchet.gate",
            ok=bool(payload.get("ok", False)),
            message=f"verdict={payload.get('verdict', '?')}",
            detail=json.dumps(payload, ensure_ascii=False, sort_keys=True),
        ))
        return cases

    for tool in tools:
        cur = _as_dict(current_tools.get(tool))
        base = _as_dict(baseline_tools.get(tool))
        cur_total = int(cur.get("gated_total", 0) or 0)
        base_total = int(base.get("gated_total", 0) or 0)
        tool_regs = [r for r in regressions if r.get("tool") == tool]
        tool_totals = [r for r in total_regressions if r.get("tool") == tool]
        tool_imps = [r for r in improvements if r.get("tool") == tool]
        ok = not tool_regs and not tool_totals
        message = f"{tool}: gated_total {base_total} -> {cur_total}"
        if tool_regs:
            message += " · regressions: " + ", ".join(
                f"{r.get('scope', '?')}:{r.get('rule', '?')} "
                f"{r.get('baseline', 0)}->{r.get('current', 0)}"
                for r in tool_regs
            )
        if tool_totals:
            message += " · total regression: " + ", ".join(
                f"{r.get('baseline', 0)}->{r.get('current', 0)}" for r in tool_totals
            )
        detail_lines = [
            f"raw_total={cur.get('raw_total', 0)}",
            f"buckets={json.dumps(cur.get('buckets', {}), ensure_ascii=False, sort_keys=True)}",
        ]
        if tool_imps:
            detail_lines.append(
                "improvements: "
                + ", ".join(
                    f"{r.get('scope', '?')}:{r.get('rule', '?')} "
                    f"{r.get('baseline', 0)}->{r.get('current', 0)}"
                    for r in tool_imps
                )
            )
        cases.append(Case(
            name=f"ratchet.{tool}",
            ok=ok,
            message="" if ok else message,
            detail="\n".join(detail_lines),
        ))

    gate_ok = bool(payload.get("ok", not regressions and not total_regressions))
    gate_message = (
        f"verdict={payload.get('verdict', '?')} · rule regressions={len(regressions)}"
        f" · tool total regressions={len(total_regressions)}"
    )
    cases.append(Case(
        name="ratchet.gate",
        ok=gate_ok,
        message="" if gate_ok else gate_message,
        detail=gate_message,
    ))
    return cases


def bucket_cases(payload: dict[str, Any]) -> list[Case]:
    """``bucket-budget.json`` → 버킷별 예산 게이트 케이스(+ 전체 게이트)."""
    buckets = _as_dict(payload.get("buckets"))
    cases: list[Case] = []
    for bucket in sorted(buckets):
        spec = _as_dict(buckets.get(bucket))
        violations = _as_list(spec.get("violations"))
        warnings = _as_list(spec.get("warnings"))
        ok = bool(spec.get("ok", not violations)) and not violations
        status = str(spec.get("status", "PASS" if ok else "FAIL"))
        summary = (
            f"{bucket}: {status} · total={spec.get('total', 0)} "
            f"cap={spec.get('cap', 0)} delta={spec.get('delta', 0)}"
        )
        detail_lines = [summary]
        if violations:
            detail_lines.append("violations: " + "; ".join(_fmt_violation(v) for v in violations))
        if warnings:
            detail_lines.append("warnings: " + "; ".join(_fmt_violation(w) for w in warnings))
        cases.append(Case(
            name=f"bucket.{bucket}",
            ok=ok,
            message="" if ok else "; ".join(_fmt_violation(v) for v in violations) or summary,
            detail="\n".join(detail_lines),
            system_out="\n".join(_fmt_violation(w) for w in warnings),
        ))

    overall_violations = _as_list(payload.get("violations"))
    overall_warnings = _as_list(payload.get("warnings"))
    gate_ok = bool(payload.get("ok", not overall_violations)) and not overall_violations
    gate_message = (
        f"verdict={payload.get('verdict', '?')} · violations={len(overall_violations)}"
        f" · warnings={len(overall_warnings)}"
    )
    cases.append(Case(
        name="bucket.gate",
        ok=gate_ok,
        message="" if gate_ok else gate_message,
        detail=gate_message,
    ))
    return cases


def ledger_cases(payload: dict[str, Any]) -> list[Case]:
    """``suppression-ledger.json`` → 대장 항목별 대조 + 위반별 케이스."""
    entries = _as_list(payload.get("entries"))
    violations = _as_list(payload.get("violations"))
    cases: list[Case] = []
    for index, raw in enumerate(entries):
        entry = _as_dict(raw)
        entry_id = str(entry.get("id") or f"entry-{index + 1}")
        status = str(entry.get("status", "?"))
        matched = entry.get("matched", True)
        ok = status == "ok" and matched is not False
        message = (
            f"{entry_id}: status={status} matched={matched} "
            f"({entry.get('tool', '?')} {entry.get('rule_id', '?')} {entry.get('file', '?')})"
        )
        cases.append(Case(
            name=f"ledger.{entry_id}",
            ok=ok,
            message="" if ok else message,
            detail=(
                f"owner={entry.get('owner', '?')} created_on={entry.get('created_on', '?')} "
                f"expires_on={entry.get('expires_on', '?')}"
            ),
        ))
    for index, raw in enumerate(violations):
        violation = _as_dict(raw)
        kind = str(violation.get("kind", "violation"))
        detail = str(violation.get("detail", ""))
        where = (
            f"{violation.get('file', '-')}:{violation.get('line', '-')} "
            f"{violation.get('tool', '-')} {violation.get('rule_id', '-')}"
        )
        cases.append(Case(
            name=f"ledger.violation.{index + 1}.{kind}",
            ok=False,
            message=f"{kind}: {detail}" if detail else kind,
            detail=where,
        ))
    gate_ok = bool(payload.get("ok", not violations)) and not violations
    gate_message = (
        f"entries={payload.get('entries_total', len(entries))} "
        f"matched={payload.get('matched_total', 0)} violations={len(violations)}"
    )
    cases.append(Case(
        name="ledger.gate",
        ok=gate_ok,
        message="" if gate_ok else gate_message,
        detail=gate_message,
    ))
    return cases


def mutation_cases(payload: dict[str, Any], prefix: str) -> list[Case]:
    """``mutation-compare.json`` / ``c-mutation-compare.json`` → 뮤턴트별 판정."""
    mutants = _as_list(payload.get("mutants"))
    cases: list[Case] = []
    for index, raw in enumerate(mutants):
        mutant = _as_dict(raw)
        mutant_id = str(mutant.get("id") or f"M{index + 1:02d}")
        title = str(mutant.get("title", ""))
        quadrant = str(mutant.get("quadrant", "?"))
        expected = str(mutant.get("expected_quadrant", "?"))
        missing = mutant.get("missing_rules")
        ok = bool(mutant.get("ok", False))
        message = (
            f"{mutant_id} {title}: quadrant={quadrant} expected={expected}"
            f" · static_ok={mutant.get('static_ok', '?')}"
            f" · dynamic_ok={mutant.get('dynamic_ok', '?')}"
        )
        if missing:
            message += f" · missing_rules={json.dumps(missing, ensure_ascii=False, sort_keys=True)}"
        detail = (
            f"file={mutant.get('file', '?')} · mutation={mutant.get('mutation', '')}"
        )
        cases.append(Case(
            name=f"{prefix}.{mutant_id}",
            ok=ok,
            message="" if ok else message,
            detail=detail,
        ))

    matrix = _as_dict(payload.get("matrix"))
    expected_matrix = _as_dict(payload.get("expected_matrix"))
    matrix_ok = matrix == expected_matrix and bool(matrix)
    matrix_message = (
        f"matrix={json.dumps(matrix, ensure_ascii=False, sort_keys=True)} "
        f"expected={json.dumps(expected_matrix, ensure_ascii=False, sort_keys=True)}"
    )
    cases.append(Case(
        name=f"{prefix}.matrix",
        ok=matrix_ok,
        message="" if matrix_ok else matrix_message,
        detail=matrix_message,
    ))
    gate_ok = bool(payload.get("ok", False))
    gate_message = f"ok={gate_ok} · mutants={len(mutants)}"
    cases.append(Case(
        name=f"{prefix}.gate",
        ok=gate_ok,
        message="" if gate_ok else gate_message,
        detail=gate_message,
    ))
    return cases


# ── 리포트 읽기 · 스위트 조립 ──────────────────────────────────────────────────
def load_report(path: Path) -> tuple[dict[str, Any] | None, str]:
    """JSON 리포트를 읽는다. (payload, 오류 메시지) — 없으면 (None, "missing")."""
    if not path.exists():
        return None, "missing"
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        return None, f"unreadable: {exc}"
    if not isinstance(data, dict):
        return None, "unreadable: top-level JSON is not an object"
    return data, ""


def build_suite(name: str, path: Path) -> Suite:
    """리포트 파일 하나를 해당 스위트로 바꾼다."""
    payload, error = load_report(path)
    if payload is None:
        message = (
            f"report not found: {path.name}"
            if error == "missing"
            else f"report invalid: {path.name} ({error})"
        )
        # 없는 리포트는 skipped, 깨진 리포트는 failure 로 남긴다.
        case = Case(
            name=f"{name}.report",
            ok=error == "missing",
            skipped=error == "missing",
            message=message,
        )
        return Suite(name=name, cases=[case])

    if name == "ratchet":
        cases = ratchet_cases(payload)
    elif name == "bucket-budget":
        cases = bucket_cases(payload)
    elif name == "suppression-ledger":
        cases = ledger_cases(payload)
    elif name == "mutation-compare":
        cases = mutation_cases(payload, "mutation")
    elif name == "c-mutation-compare":
        cases = mutation_cases(payload, "c-mutation")
    else:  # 알려지지 않은 스위트 — 통과로 조용히 넘기지 않는다.
        cases = [Case(
            name=f"{name}.report", ok=False, message=f"unknown suite: {name}"
        )]

    timestamp = str(payload.get("generated_at", "") or "")
    seconds = _as_float(payload.get("seconds"))
    return Suite(name=name, cases=cases, time=seconds, timestamp=timestamp)


def build_testsuites(reports_dir: Path) -> ET.Element:
    """리포트 폴더 → JUnit XML 루트 요소(``<testsuites>``)."""
    suites = [
        build_suite(name, reports_dir / filename) for name, filename in REPORT_FILES
    ]
    return to_xml(suites)


def _counts(cases: Sequence[Case]) -> tuple[int, int, int]:
    """(tests, failures, skipped) — 실패는 skip 이 아닌 비통과 케이스."""
    tests = len(cases)
    skipped = sum(1 for c in cases if c.skipped)
    failures = sum(1 for c in cases if not c.ok and not c.skipped)
    return tests, failures, skipped


def to_xml(suites: Sequence[Suite]) -> ET.Element:
    """스위트 목록 → ``<testsuites>`` 요소(카운트·시간 속성 포함)."""
    total_tests = total_failures = total_skipped = 0
    total_time = 0.0
    root = ET.Element("testsuites", {"name": SUITE_PREFIX})
    for suite in suites:
        tests, failures, skipped = _counts(suite.cases)
        total_tests += tests
        total_failures += failures
        total_skipped += skipped
        total_time += suite.time
        classname = f"{SUITE_PREFIX}.{suite.name}"
        attrs: dict[str, str] = {
            "name": classname,
            "tests": str(tests),
            "failures": str(failures),
            "errors": "0",
            "skipped": str(skipped),
            "time": f"{suite.time:.2f}",
        }
        if suite.timestamp:
            attrs["timestamp"] = suite.timestamp
        suite_el = ET.SubElement(root, "testsuite", attrs)
        for case in suite.cases:
            case_el = ET.SubElement(suite_el, "testcase", {
                "classname": classname,
                "name": case.name,
                "time": "0.00",
            })
            if case.skipped:
                ET.SubElement(case_el, "skipped", {"message": case.message})
            elif not case.ok:
                failure = ET.SubElement(case_el, "failure", {
                    "message": case.message or "gate failed",
                    "type": "GateFailure",
                })
                failure.text = case.detail or case.message
            elif case.system_out:
                ET.SubElement(case_el, "system-out").text = case.system_out
    root.set("tests", str(total_tests))
    root.set("failures", str(total_failures))
    root.set("errors", "0")
    root.set("skipped", str(total_skipped))
    root.set("time", f"{total_time:.2f}")
    return root


def _indent(element: ET.Element, level: int = 0) -> None:
    """2칸 들여쓰기(``ET.indent`` 는 3.9+ 이지만 출력 폭을 고정한다)."""
    pad = "\n" + "  " * level
    if len(element):
        if not element.text or not element.text.strip():
            element.text = pad + "  "
        for child in element:
            _indent(child, level + 1)
        if not child.tail or not child.tail.strip():
            child.tail = pad
    if level and (not element.tail or not element.tail.strip()):
        element.tail = pad


def parse_junit_xml(text: str) -> ET.Element:
    """JUnit XML 문자열을 다시 파싱한다(검증·테스트용 — 자기 산출물 전용)."""
    return ET.fromstring(text)


def render_xml(root: ET.Element) -> str:
    """XML 선언 + 들여쓰기된 문자열."""
    cloned = parse_junit_xml(ET.tostring(root, encoding="unicode"))
    _indent(cloned)
    body = ET.tostring(cloned, encoding="unicode")
    return '<?xml version="1.0" encoding="utf-8"?>\n' + body + "\n"


def summary(root: ET.Element) -> str:
    """CI 로그·단계 요약에 남길 한 줄."""
    return (
        f"[static-junit] tests={root.get('tests', '0')} "
        f"failures={root.get('failures', '0')} skipped={root.get('skipped', '0')} "
        f"suites={len(root.findall('testsuite'))}"
    )


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="정적 분석 게이트 결과 JSON → 표준 JUnit XML 변환기"
    )
    parser.add_argument(
        "--reports", default=str(DEFAULT_REPORTS),
        help="게이트 결과 JSON 이 있는 폴더(기본: reports/static-analysis)",
    )
    parser.add_argument(
        "--out", default=str(DEFAULT_OUT),
        help="출력 JUnit XML 경로(기본: reports/static-analysis/static-analysis-junit.xml)",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    reports_dir = Path(args.reports)
    if not reports_dir.is_absolute():
        reports_dir = ROOT / reports_dir
    out_path = Path(args.out)
    if not out_path.is_absolute():
        out_path = ROOT / out_path

    root = build_testsuites(reports_dir)
    try:
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(render_xml(root), encoding="utf-8")
    except OSError as exc:
        print(f"[static-junit] 쓰기 실패: {exc}", file=sys.stderr)
        return 2
    print(f"{summary(root)} -> {out_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
