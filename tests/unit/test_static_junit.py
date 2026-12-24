"""정적 분석 결과 JSON → JUnit XML 변환기 단위 테스트 — 정적 분석 QA #8.

XML 유효성 · testcase/failure/skipped 개수 일치 · 실패 message 포함 · 리포트 누락
skipped · 깨진 JSON failure · CLI 산출물 재파싱 계약을 본다.
"""

from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any

from experiments.static_analysis import static_junit as J


def _write_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")


def _ratchet_ok() -> dict[str, Any]:
    tools = {
        "ruff": {
            "gated_total": 5576, "raw_total": 9708,
            "buckets": {"critical_security": 128, "style": 5148, "type_bug": 300},
        },
        "mypy": {"gated_total": 459, "raw_total": 459, "buckets": {}},
    }
    return {
        "ok": True, "verdict": "PASS", "seconds": 9.63,
        "generated_at": "2026-12-24T04:24:44+00:00",
        "baseline_tools": copy.deepcopy(tools), "current_tools": tools,
        "regressions": [], "total_regressions": [],
        "improvements": [], "total_improvements": [],
    }


def _bucket_ok() -> dict[str, Any]:
    return {
        "ok": True, "verdict": "PASS", "seconds": 9.57,
        "generated_at": "2026-12-24T04:24:54+00:00",
        "violations": [], "warnings": [],
        "buckets": {
            "critical_security": {
                "total": 283, "cap": 283, "delta": 0, "status": "PASS",
                "ok": True, "violations": [], "warnings": [],
            },
            "type_bug": {
                "total": 759, "cap": 759, "delta": 0, "status": "PASS",
                "ok": True, "violations": [], "warnings": [],
            },
            "style": {
                "total": 5148, "cap": 5148, "target": 5148, "delta": 0,
                "status": "PASS", "ok": True, "violations": [], "warnings": [],
            },
        },
    }


def _ledger_ok() -> dict[str, Any]:
    return {
        "ok": True, "generated_at": "2026-12-24T13:24:54+09:00",
        "entries_total": 2, "matched_total": 2, "violations": [],
        "entries": [
            {
                "id": "SUP-001", "status": "ok", "matched": True,
                "tool": "ruff", "rule_id": "E402",
                "file": "experiments/static_analysis/baseline_ratchet.py",
                "owner": "static-analysis-qa",
                "created_on": "2026-12-24", "expires_on": "2027-06-30",
            },
            {
                "id": "SUP-002", "status": "ok", "matched": True,
                "tool": "bandit", "rule_id": "B101",
                "file": "experiments/static_analysis/python_samples/fixed_samples.py",
                "owner": "static-analysis-qa",
                "created_on": "2026-12-24", "expires_on": "2027-06-30",
            },
        ],
    }


def _mutation_ok() -> dict[str, Any]:
    return {
        "ok": True, "seconds": 9.46,
        "generated_at": "2026-12-24T04:24:12+00:00",
        "matrix": {"both": 2, "dynamic_only": 4, "neither": 1,
                   "static_only": 5, "total": 12},
        "expected_matrix": {"both": 2, "dynamic_only": 4, "neither": 1,
                            "static_only": 5, "total": 12},
        "mutants": [
            {
                "id": "M01", "title": "경계값 오프바이원", "ok": True,
                "quadrant": "dynamic_only", "expected_quadrant": "dynamic_only",
                "static_ok": True, "dynamic_ok": True, "missing_rules": {},
                "file": "m01_off_by_one.py", "mutation": "range(len(values) - 1)",
            },
            {
                "id": "M02", "title": "부호 반전", "ok": True,
                "quadrant": "dynamic_only", "expected_quadrant": "dynamic_only",
                "static_ok": True, "dynamic_ok": True, "missing_rules": {},
                "file": "m02_sign.py", "mutation": "-x",
            },
        ],
    }


def _c_mutation_ok() -> dict[str, Any]:
    return {
        "ok": True, "seconds": 3.59,
        "generated_at": "2026-12-24T04:24:22+00:00",
        "matrix": {"both": 4, "dynamic_only": 2, "neither": 1,
                   "static_only": 3, "total": 10},
        "expected_matrix": {"both": 4, "dynamic_only": 2, "neither": 1,
                            "static_only": 3, "total": 10},
        "mutants": [
            {
                "id": "C01", "title": "오프바이원 루프 경계", "ok": True,
                "quadrant": "dynamic_only", "expected_quadrant": "dynamic_only",
                "static_ok": True, "dynamic_ok": True, "missing_rules": [],
                "file": "c01_off_by_one.c", "mutation": "i < count - 1",
            },
        ],
    }


def _all_reports() -> dict[str, dict[str, Any]]:
    return {
        "ratchet.json": _ratchet_ok(),
        "bucket-budget.json": _bucket_ok(),
        "suppression-ledger.json": _ledger_ok(),
        "mutation-compare.json": _mutation_ok(),
        "c-mutation-compare.json": _c_mutation_ok(),
    }


def _assert_counts_consistent(root: Any) -> None:
    """부모 testsuites 와 각 testsuite 의 tests/failures/skipped 가 자식과 같다."""
    suites = root.findall("testsuite")
    assert len(suites) == len(J.REPORT_FILES)
    total_tests = total_failures = total_skipped = 0
    for suite in suites:
        cases = suite.findall("testcase")
        failures = sum(1 for c in cases if c.find("failure") is not None)
        skipped = sum(1 for c in cases if c.find("skipped") is not None)
        assert int(suite.get("tests", "-1")) == len(cases)
        assert int(suite.get("failures", "-1")) == failures
        assert int(suite.get("skipped", "-1")) == skipped
        assert int(suite.get("errors", "-1")) == 0
        # 실패·건너뜀은 서로 배타적이다
        assert all(
            not (c.find("failure") is not None and c.find("skipped") is not None)
            for c in cases
        )
        total_tests += len(cases)
        total_failures += failures
        total_skipped += skipped
    assert int(root.get("tests", "-1")) == total_tests
    assert int(root.get("failures", "-1")) == total_failures
    assert int(root.get("skipped", "-1")) == total_skipped


def _roundtrip(root: Any) -> Any:
    parsed = J.parse_junit_xml(J.render_xml(root))
    _assert_counts_consistent(parsed)
    return parsed


# ── 1. 행복 경로 — 모든 게이트 통과 ─────────────────────────────────────────
def test_all_reports_become_passing_junit_xml(tmp_path: Path) -> None:
    for filename, payload in _all_reports().items():
        _write_json(tmp_path / filename, payload)
    root = _roundtrip(J.build_testsuites(tmp_path))

    assert root.tag == "testsuites"
    assert root.get("name") == "static-analysis"
    by_name = {s.get("name"): s for s in root.findall("testsuite")}
    assert list(by_name) == [
        "static-analysis.ratchet",
        "static-analysis.bucket-budget",
        "static-analysis.suppression-ledger",
        "static-analysis.mutation-compare",
        "static-analysis.c-mutation-compare",
    ]
    assert int(by_name["static-analysis.ratchet"].get("tests")) == 3  # ruff·mypy·gate
    assert int(by_name["static-analysis.bucket-budget"].get("tests")) == 4
    ledger_suite = by_name["static-analysis.suppression-ledger"]
    assert int(ledger_suite.get("tests")) == 3  # 2+gate
    mutation_suite = by_name["static-analysis.mutation-compare"]
    assert int(mutation_suite.get("tests")) == 4  # 2+matrix+gate
    cmut_suite = by_name["static-analysis.c-mutation-compare"]
    assert int(cmut_suite.get("tests")) == 3
    assert root.get("failures") == "0"
    assert root.get("skipped") == "0"
    # XML 선언과 재파싱 가능
    text = J.render_xml(J.build_testsuites(tmp_path))
    assert text.startswith('<?xml version="1.0" encoding="utf-8"?>')
    J.parse_junit_xml(text)


def test_summary_line_reports_counts(tmp_path: Path) -> None:
    for filename, payload in _all_reports().items():
        _write_json(tmp_path / filename, payload)
    line = J.summary(J.build_testsuites(tmp_path))
    assert line.startswith("[static-junit] tests=17 failures=0 skipped=0 suites=5")


# ── 2. 실패 케이스 — message · detail 포함 ──────────────────────────────────
def test_ratchet_regression_fails_tool_and_gate_with_message(tmp_path: Path) -> None:
    payload = _ratchet_ok()
    entry = {"tool": "ruff", "scope": "source", "rule": "E501",
             "baseline": 4867, "current": 4870, "delta": 3}
    payload["ok"] = False
    payload["verdict"] = "FAIL"
    payload["regressions"] = [entry]
    total = {"tool": "ruff", "baseline": 5576, "current": 5579, "delta": 3}
    payload["total_regressions"] = [total]
    payload["current_tools"]["ruff"]["gated_total"] = 5579
    _write_json(tmp_path / "ratchet.json", payload)
    root = _roundtrip(J.build_testsuites(tmp_path))
    ratchet = root.find("testsuite")
    assert ratchet is not None and ratchet.get("name") == "static-analysis.ratchet"
    assert ratchet.get("failures") == "2"
    cases = {c.get("name"): c for c in ratchet.findall("testcase")}
    ruff_failure = cases["ratchet.ruff"].find("failure")
    assert ruff_failure is not None
    assert "source:E501 4867->4870" in (ruff_failure.get("message") or "")
    assert "gated_total 5576 -> 5579" in (ruff_failure.get("message") or "")
    assert ruff_failure.text and "raw_total" in ruff_failure.text
    assert cases["ratchet.mypy"].find("failure") is None
    gate_failure = cases["ratchet.gate"].find("failure")
    assert gate_failure is not None
    assert "rule regressions=1" in (gate_failure.get("message") or "")


def test_bucket_violation_fails_with_violation_message(tmp_path: Path) -> None:
    payload = _bucket_ok()
    violation = {"kind": "total_over_cap", "bucket": "style",
                 "cap": 5148, "current": 5150, "delta": 2}
    payload["ok"] = False
    payload["verdict"] = "FAIL"
    payload["violations"] = [violation]
    payload["buckets"]["style"].update({
        "total": 5150, "delta": 2, "status": "FAIL", "ok": False,
        "violations": [violation],
    })
    _write_json(tmp_path / "bucket-budget.json", payload)
    root = _roundtrip(J.build_testsuites(tmp_path))
    bucket_suite = [s for s in root.findall("testsuite")
                    if s.get("name") == "static-analysis.bucket-budget"][0]
    cases = {c.get("name"): c for c in bucket_suite.findall("testcase")}
    failure = cases["bucket.style"].find("failure")
    assert failure is not None
    assert "total_over_cap" in (failure.get("message") or "")
    assert "cap=5148" in (failure.get("message") or "")
    assert "current=5150" in (failure.get("message") or "")
    assert cases["bucket.critical_security"].find("failure") is None
    assert cases["bucket.gate"].find("failure") is not None
    assert bucket_suite.get("failures") == "2"


def test_bucket_warning_stays_passing_with_system_out(tmp_path: Path) -> None:
    payload = _bucket_ok()
    warning = {"kind": "above_target", "bucket": "style",
               "target": 5148, "current": 5149, "gap": 1, "headroom": 51}
    payload["warnings"] = [warning]
    payload["buckets"]["style"].update({
        "status": "WARN", "ok": True, "warnings": [warning],
    })
    _write_json(tmp_path / "bucket-budget.json", payload)
    root = _roundtrip(J.build_testsuites(tmp_path))
    bucket_suite = [s for s in root.findall("testsuite")
                    if s.get("name") == "static-analysis.bucket-budget"][0]
    cases = {c.get("name"): c for c in bucket_suite.findall("testcase")}
    style = cases["bucket.style"]
    assert style.find("failure") is None
    out = style.find("system-out")
    assert out is not None and "above_target" in (out.text or "")
    assert root.get("failures") == "0"


def test_ledger_stale_entry_and_violation_fail(tmp_path: Path) -> None:
    payload = _ledger_ok()
    payload["ok"] = False
    payload["entries"][1].update({"status": "stale", "matched": False})
    payload["entries_total"] = 2
    payload["matched_total"] = 1
    violation = {
        "kind": "stale", "file": "experiments/static_analysis/x.py",
        "line": None, "tool": "ruff", "rule_id": "E402",
        "detail": "대장 항목이 코드에서 사라졌다",
    }
    payload["violations"] = [violation]
    _write_json(tmp_path / "suppression-ledger.json", payload)
    root = _roundtrip(J.build_testsuites(tmp_path))
    ledger = [s for s in root.findall("testsuite")
              if s.get("name") == "static-analysis.suppression-ledger"][0]
    cases = {c.get("name"): c for c in ledger.findall("testcase")}
    stale = cases["ledger.SUP-002"].find("failure")
    assert stale is not None
    assert "status=stale" in (stale.get("message") or "")
    assert "matched=False" in (stale.get("message") or "")
    assert cases["ledger.SUP-001"].find("failure") is None
    violation_case = [c for n, c in cases.items() if n.startswith("ledger.violation.")]
    assert len(violation_case) == 1
    vf = violation_case[0].find("failure")
    assert vf is not None and "stale" in (vf.get("message") or "")
    assert "experiments/static_analysis/x.py" in (vf.text or "")
    assert cases["ledger.gate"].find("failure") is not None
    assert ledger.get("failures") == "3"


def test_mutation_missing_rule_and_matrix_mismatch_fail(tmp_path: Path) -> None:
    payload = _mutation_ok()
    payload["ok"] = False
    payload["mutants"][0].update({
        "ok": False, "quadrant": "neither", "missing_rules": {"ruff": ["F841"]},
    })
    payload["matrix"] = {"both": 2, "dynamic_only": 3, "neither": 2,
                         "static_only": 5, "total": 12}
    _write_json(tmp_path / "mutation-compare.json", payload)
    root = _roundtrip(J.build_testsuites(tmp_path))
    suite = [s for s in root.findall("testsuite")
             if s.get("name") == "static-analysis.mutation-compare"][0]
    cases = {c.get("name"): c for c in suite.findall("testcase")}
    failure = cases["mutation.M01"].find("failure")
    assert failure is not None
    assert "quadrant=neither expected=dynamic_only" in (failure.get("message") or "")
    assert "missing_rules=" in (failure.get("message") or "")
    assert cases["mutation.M02"].find("failure") is None
    matrix_failure = cases["mutation.matrix"].find("failure")
    assert matrix_failure is not None
    assert "dynamic_only" in (matrix_failure.get("message") or "")
    assert cases["mutation.gate"].find("failure") is not None
    assert suite.get("failures") == "3"


def test_c_mutation_failure_includes_field_names(tmp_path: Path) -> None:
    payload = _c_mutation_ok()
    payload["ok"] = False
    payload["mutants"][0].update({
        "ok": False, "static_ok": False,
        "missing_rules": ["arrayIndexOutOfBounds"],
        "quadrant": "both", "expected_quadrant": "static_only",
    })
    _write_json(tmp_path / "c-mutation-compare.json", payload)
    root = _roundtrip(J.build_testsuites(tmp_path))
    suite = [s for s in root.findall("testsuite")
             if s.get("name") == "static-analysis.c-mutation-compare"][0]
    cases = {c.get("name"): c for c in suite.findall("testcase")}
    failure = cases["c-mutation.C01"].find("failure")
    assert failure is not None
    assert "static_ok=False" in (failure.get("message") or "")
    assert "arrayIndexOutOfBounds" in (failure.get("message") or "")


# ── 3. 리포트 누락(skipped) · 깨진 JSON(failure) ────────────────────────────
def test_missing_reports_become_skipped_cases(tmp_path: Path) -> None:
    _write_json(tmp_path / "ratchet.json", _ratchet_ok())
    root = _roundtrip(J.build_testsuites(tmp_path))
    by_name = {s.get("name"): s for s in root.findall("testsuite")}
    skipped_suite = by_name["static-analysis.c-mutation-compare"]
    assert skipped_suite.get("tests") == "1"
    assert skipped_suite.get("skipped") == "1"
    assert skipped_suite.get("failures") == "0"
    case = skipped_suite.find("testcase")
    assert case is not None
    skip = case.find("skipped")
    assert skip is not None and "report not found: c-mutation-compare.json" in (
        skip.get("message") or ""
    )
    assert root.get("skipped") == "4"
    assert root.get("failures") == "0"


def test_corrupt_report_is_a_failure_not_skipped(tmp_path: Path) -> None:
    _write_json(tmp_path / "ratchet.json", _ratchet_ok())
    (tmp_path / "bucket-budget.json").write_text("{not json", encoding="utf-8")
    root = _roundtrip(J.build_testsuites(tmp_path))
    bucket_suite = [s for s in root.findall("testsuite")
                    if s.get("name") == "static-analysis.bucket-budget"][0]
    assert bucket_suite.get("skipped") == "0"
    assert bucket_suite.get("failures") == "1"
    failure = bucket_suite.find("testcase/failure")
    assert failure is not None
    assert "report invalid: bucket-budget.json" in (failure.get("message") or "")
    assert root.get("failures") == "1"


# ── 4. XML 이스케이프 ───────────────────────────────────────────────────────
def test_special_characters_are_escaped_and_roundtrip() -> None:
    cases = [J.Case(
        name="case.<weird>&name",
        ok=False,
        message='bad <tag> & "quote"',
        detail="line1 & <line2>",
    )]
    root = J.to_xml([J.Suite(name="demo", cases=cases, time=1.5)])
    parsed = J.parse_junit_xml(J.render_xml(root))
    case = parsed.find("testsuite/testcase")
    assert case is not None and case.get("name") == "case.<weird>&name"
    failure = case.find("failure")
    assert failure is not None
    assert failure.get("message") == 'bad <tag> & "quote"'
    assert failure.text == "line1 & <line2>"


def test_unknown_suite_name_is_not_silently_passed() -> None:
    suite = J.build_suite("mystery", Path("/nonexistent/mystery.json"))
    # 파일이 없으면 skipped — 그 판정은 load_report 몫이고 여기서는 누락도 skipped
    assert suite.cases[0].skipped is True
    payload, error = J.load_report(Path("/nonexistent/mystery.json"))
    assert payload is None and error == "missing"


# ── 5. CLI ───────────────────────────────────────────────────────────────────
def test_cli_writes_parseable_xml_with_matching_counts(tmp_path: Path) -> None:
    reports = tmp_path / "reports"
    for filename, payload in _all_reports().items():
        _write_json(reports / filename, payload)
    out = tmp_path / "out" / "static-analysis-junit.xml"
    code = J.main(["--reports", str(reports), "--out", str(out)])
    assert code == 0
    assert out.exists()
    root = J.parse_junit_xml(out.read_text(encoding="utf-8"))
    _assert_counts_consistent(root)
    assert root.get("failures") == "0"
    assert root.get("skipped") == "0"
    assert out.read_text(encoding="utf-8").startswith("<?xml version=")


def test_cli_handles_empty_reports_dir_with_all_skipped(tmp_path: Path) -> None:
    out = tmp_path / "empty.xml"
    code = J.main(["--reports", str(tmp_path / "nope"), "--out", str(out)])
    assert code == 0
    root = J.parse_junit_xml(out.read_text(encoding="utf-8"))
    _assert_counts_consistent(root)
    assert root.get("tests") == "5"
    assert root.get("skipped") == "5"
    assert root.get("failures") == "0"
