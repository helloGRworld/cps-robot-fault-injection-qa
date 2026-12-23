"""baseline/ratchet 게이트 — 분류·집계·비교·JSON 왕복 단위 테스트."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from experiments.static_analysis import baseline_ratchet as R
from experiments.static_analysis import gate_static as G


def _finding(tool: str, rule: str, file: str, severity: str = "error") -> G.Finding:
    return G.Finding(
        tool=tool, rule=rule, severity=severity, file=file, line=1, message=rule
    )


def _env() -> dict[str, Any]:
    return {
        "python": "3.12.0",
        "platform": "test",
        "machine": "x86_64",
        "tools": {name: f"{name} 0.0" for name in G.TOOL_NAMES},
    }


def _counts() -> dict[str, dict[str, Any]]:
    return {
        "cppcheck": R.aggregate_tool(
            "cppcheck",
            [_finding("cppcheck", "useStlAlgorithm", "cpp/a.cpp", "style")],
        ),
        "ruff": R.aggregate_tool(
            "ruff",
            [
                _finding("ruff", "E501", "experiments/a.py"),
                _finding("ruff", "F401", "experiments/b.py"),
                _finding("ruff", "S101", "tests/unit/test_a.py"),
                _finding("ruff", "S101", "tests/unit/test_a.py"),
            ],
        ),
        "mypy": R.aggregate_tool(
            "mypy", [_finding("mypy", "index", "experiments/a.py")]
        ),
        "bandit": R.aggregate_tool(
            "bandit",
            [
                _finding("bandit", "B101", "tests/unit/test_a.py", "low"),
                _finding("bandit", "B311", "experiments/a.py", "low"),
            ],
        ),
    }


# ── 1. 경로 정규화 · scope 분리 ────────────────────────────────────────────


def test_normalize_path_makes_absolute_and_relative_agree() -> None:
    root = R.ROOT
    absolute = str(root / "tests" / "unit" / "test_a.py")
    assert R.normalize_path(absolute) == "tests/unit/test_a.py"
    assert R.normalize_path("./experiments/a.py") == "experiments/a.py"
    assert R.normalize_path("experiments/a.py") == "experiments/a.py"


def test_scope_of_separates_tests_from_source() -> None:
    assert R.scope_of("tests/unit/test_a.py") == "test"
    assert R.scope_of("cpp/safety_monitor/tests/t.cpp") == "test"
    assert R.scope_of("experiments/static_analysis/gate_static.py") == "source"
    assert R.scope_of("fault_injector/proxy_node.py") == "source"


# ── 2. 버킷 · 테스트 관용구 분리 ───────────────────────────────────────────


def test_bucket_of_priority() -> None:
    assert R.bucket_of("ruff", "S602", "error") == R.BUCKET_CRITICAL
    assert R.bucket_of("ruff", "F401", "error") == R.BUCKET_TYPE
    assert R.bucket_of("ruff", "B006", "error") == R.BUCKET_TYPE
    assert R.bucket_of("ruff", "E501", "error") == R.BUCKET_STYLE
    assert R.bucket_of("ruff", "UP006", "error") == R.BUCKET_STYLE
    assert R.bucket_of("mypy", "index", "error") == R.BUCKET_TYPE
    assert R.bucket_of("bandit", "B311", "low") == R.BUCKET_CRITICAL
    assert R.bucket_of("cppcheck", "nullPointer", "warning") == R.BUCKET_CRITICAL
    assert R.bucket_of("cppcheck", "useStlAlgorithm", "style") == R.BUCKET_STYLE
    assert R.bucket_of("cppcheck", "someWarning", "warning") == R.BUCKET_TYPE


def test_aggregate_tool_splits_test_asserts_as_excluded_idiom() -> None:
    findings = [
        _finding("ruff", "S101", "tests/unit/test_a.py"),
        _finding("ruff", "S101", "tests/unit/test_a.py"),
        _finding("ruff", "S101", "tests/unit/test_a.py"),
        _finding("ruff", "E501", "tests/unit/test_a.py"),
        _finding("ruff", "E501", "tests/unit/test_a.py"),
        _finding("ruff", "E501", "experiments/a.py"),
        _finding("ruff", "S602", "experiments/a.py"),
    ]
    row = R.aggregate_tool("ruff", findings)
    assert row["raw_total"] == 7
    assert row["test_all_total"] == 5
    assert row["test_idiom_total"] == 3
    assert row["excluded_total"] == 3
    assert row["source_total"] == 2
    assert row["test_total"] == 2
    assert row["gated_total"] == 4
    assert row["by_rule"] == {
        "source:E501": 1,
        "source:S602": 1,
        "test:E501": 2,
    }
    assert row["test_idiom_by_id"] == {"S101": 3}
    assert row["buckets"] == {
        R.BUCKET_CRITICAL: 1,
        R.BUCKET_TYPE: 0,
        R.BUCKET_STYLE: 3,
    }


def test_source_assert_is_not_treated_as_test_idiom() -> None:
    row = R.aggregate_tool(
        "ruff", [_finding("ruff", "S101", "experiments/physical_ai/a.py")]
    )
    assert row["test_idiom_total"] == 0
    assert row["by_rule"] == {"source:S101": 1}
    assert row["buckets"][R.BUCKET_CRITICAL] == 1


def test_bandit_b101_excluded_only_in_tests() -> None:
    findings = [
        _finding("bandit", "B101", "tests/unit/test_a.py", "low"),
        _finding("bandit", "B101", "experiments/a.py", "low"),
        _finding("bandit", "B311", "tests/unit/test_a.py", "low"),
    ]
    row = R.aggregate_tool("bandit", findings)
    assert row["test_idiom_by_id"] == {"B101": 1}
    assert row["by_rule"] == {"source:B101": 1, "test:B311": 1}
    assert row["gated_total"] == 2


# ── 3. 래칫 비교 (늘면 FAIL · 같으면 PASS · 줄면 PASS + 갱신 권고) ───────────


def test_compare_equal_counts_pass_without_recommendation() -> None:
    counts = _counts()
    result = R.compare_counts(counts, counts)
    assert result["ok"] is True
    assert result["verdict"] == "PASS"
    assert result["regressions"] == []
    assert result["improvements"] == []
    assert result["recommend_update"] is False


def test_compare_increase_fails() -> None:
    base = _counts()
    cur = _counts()
    cur["ruff"]["by_rule"]["source:E501"] = 2
    cur["ruff"]["gated_total"] += 1
    cur["ruff"]["source_total"] += 1
    result = R.compare_counts(cur, base)
    assert result["ok"] is False
    assert result["verdict"] == "FAIL"
    assert result["regressions"] == [
        {
            "tool": "ruff",
            "scope": "source",
            "rule": "E501",
            "baseline": 1,
            "current": 2,
            "delta": 1,
        }
    ]
    assert result["recommend_update"] is False


def test_compare_decrease_passes_and_recommends_lowering() -> None:
    base = _counts()
    cur = _counts()
    cur["bandit"]["by_rule"]["source:B311"] = 0
    cur["bandit"]["gated_total"] -= 1
    cur["bandit"]["source_total"] -= 1
    result = R.compare_counts(cur, base)
    assert result["ok"] is True
    assert result["verdict"] == "PASS"
    assert result["regressions"] == []
    assert result["recommend_update"] is True
    assert result["improvements"] == [
        {
            "tool": "bandit",
            "scope": "source",
            "rule": "B311",
            "baseline": 1,
            "current": 0,
            "delta": -1,
        }
    ]
    assert result["total_improvements"] == [
        {"tool": "bandit", "baseline": 1, "current": 0, "delta": -1}
    ]


def test_compare_shift_with_same_total_still_fails() -> None:
    base = _counts()
    cur = _counts()
    cur["ruff"]["by_rule"]["source:E501"] = 0
    cur["ruff"]["by_rule"]["source:F401"] = 2
    result = R.compare_counts(cur, base)
    assert cur["ruff"]["gated_total"] == base["ruff"]["gated_total"]
    assert result["ok"] is False
    assert [e["rule"] for e in result["regressions"]] == ["F401"]
    assert [e["rule"] for e in result["improvements"]] == ["E501"]


def test_compare_new_rule_is_a_regression() -> None:
    base = _counts()
    cur = _counts()
    cur["mypy"]["by_rule"]["source:attr-defined"] = 1
    cur["mypy"]["gated_total"] += 1
    result = R.compare_counts(cur, base)
    assert result["ok"] is False
    assert result["regressions"][0]["baseline"] == 0
    assert result["regressions"][0]["rule"] == "attr-defined"


def test_compare_vanished_rule_is_an_improvement() -> None:
    base = _counts()
    cur = _counts()
    del cur["cppcheck"]["by_rule"]["source:useStlAlgorithm"]
    cur["cppcheck"]["gated_total"] = 0
    cur["cppcheck"]["source_total"] = 0
    result = R.compare_counts(cur, base)
    assert result["ok"] is True
    assert result["recommend_update"] is True
    assert result["improvements"][0]["rule"] == "useStlAlgorithm"


# ── 4. JSON 직렬화 · 파싱 ──────────────────────────────────────────────────


def test_build_baseline_json_roundtrip() -> None:
    counts = _counts()
    payload = R.build_baseline(counts, _env(), generated_at="2026-12-24T00:00:00+00:00")
    text = R.serialize_baseline(payload)
    parsed = R.parse_baseline_text(text)
    assert parsed == payload
    assert parsed["schema_version"] == R.SCHEMA_VERSION
    assert parsed["generated_at"] == "2026-12-24T00:00:00+00:00"
    assert set(parsed["tools"]) == set(R.TOOL_NAMES)
    # 분리 전(raw)과 분리 후(gated)를 나란히 남긴다
    ruff = parsed["tools"]["ruff"]
    assert ruff["raw_total"] == 4
    assert ruff["test_idiom_total"] == 2
    assert ruff["gated_total"] == 2
    assert parsed["totals"]["raw_total"] == ruff["raw_total"] + 4
    assert parsed["totals"]["test_idiom_total"] == 3
    assert parsed["cleanup"]["cppcheck_useStlAlgorithm"]["after"] == 0


def test_parse_baseline_rejects_bad_schema_and_missing_tool() -> None:
    with pytest.raises(ValueError):
        R.parse_baseline_text(json.dumps({"schema_version": 99, "tools": {}}))
    with pytest.raises(ValueError):
        R.parse_baseline_text(json.dumps({"schema_version": 1, "tools": {}}))
    with pytest.raises(ValueError):
        R.parse_baseline_text("[]")


# ── 5. 진입점(CLI) ─────────────────────────────────────────────────────────


def test_main_update_baseline_then_compare(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    counts = _counts()
    monkeypatch.setattr(R.GS, "collect_environment", _env)
    monkeypatch.setattr(R, "run_counts", lambda: counts)
    baseline = tmp_path / "baseline.json"
    out_json = tmp_path / "ratchet.json"
    out_md = tmp_path / "ratchet.md"

    assert R.main(["--update-baseline", "--baseline", str(baseline)]) == 0
    assert baseline.exists()

    code = R.main([
        "--baseline", str(baseline), "--json", str(out_json), "--md", str(out_md),
    ])
    assert code == 0
    result = json.loads(out_json.read_text(encoding="utf-8"))
    assert result["ok"] is True
    assert result["verdict"] == "PASS"
    assert result["recommend_update"] is False
    assert "PASS" in out_md.read_text(encoding="utf-8")

    bigger = _counts()
    bigger["ruff"]["by_rule"]["source:E501"] = 2
    bigger["ruff"]["gated_total"] += 1
    monkeypatch.setattr(R, "run_counts", lambda: bigger)
    assert R.main(["--baseline", str(baseline), "--json", str(out_json)]) == 1
    assert json.loads(out_json.read_text(encoding="utf-8"))["verdict"] == "FAIL"


def test_main_returns_2_when_tools_missing(monkeypatch: pytest.MonkeyPatch) -> None:
    env = _env()
    env["tools"]["cppcheck"] = None
    monkeypatch.setattr(R.GS, "collect_environment", lambda: env)
    assert R.main(["--baseline", str(Path("nope.json"))]) == 2
