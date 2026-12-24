"""정적 vs 동적(뮤테이션) 검출 비교 계약 — 정적 분석 QA #5.

뮤턴트 12종 카탈로그(4사분면 분포) · 억제 주석 없는 표본 · classify 4칸 ·
evaluate_mutant 판정(정적 규칙 ID·동적 킬/생존·사분면) · 스텁 CLI(PASS/FAIL/도구 없음) ·
실도구 통합을 본다.
"""

from __future__ import annotations

import json
from collections import Counter
from pathlib import Path
from typing import Any

import pytest

from experiments.static_analysis import gate_static as G
from experiments.static_analysis import mutation_compare as MC

TOOLS = ("ruff", "mypy", "bandit")
EXPECTED_MATRIX = {
    "both": 2, "static_only": 5, "dynamic_only": 4, "neither": 1, "total": 12,
}


def _finding(tool: str, rule: str) -> G.Finding:
    return G.Finding(tool, rule, "error", "sample", 1, rule)


def _stub_environment() -> dict[str, Any]:
    return {
        "python": "3.12.0",
        "platform": "test",
        "machine": "x86_64",
        "tools": {name: f"{name} 0.0" for name in G.TOOL_NAMES},
        "pytest": "pytest 0.0",
    }


def _scanner(extra: dict[str, dict[str, list[str]]] | None = None) -> Any:
    """기대 정적 규칙을 그대로 내는 가짜 스캐너(extra 로 뮤턴트별 덮어쓰기)."""
    by_file = {mutant.file: mutant for mutant in MC.MUTANTS}
    extra = extra or {}

    def fake_scan(path: Path) -> dict[str, list[G.Finding]]:
        findings: dict[str, list[G.Finding]] = {tool: [] for tool in TOOLS}
        if path.name in extra:
            for tool, rules in extra[path.name].items():
                findings[tool] = [_finding(tool, rule) for rule in rules]
            return findings
        mutant = by_file[path.name]
        for tool, rules in mutant.expected_static_rules:
            findings[tool] = [_finding(tool, rule) for rule in rules]
        return findings

    return fake_scan


def _dynamic(killed_override: dict[str, bool] | None = None) -> Any:
    """기대 킬/생존을 그대로 내는 가짜 동적 러너."""
    by_test = {mutant.test: mutant for mutant in MC.MUTANTS}
    override = killed_override or {}

    def fake_run(test_path: Path) -> dict[str, Any]:
        if test_path.name in override:
            killed = override[test_path.name]
        else:
            killed = by_test[test_path.name].expected_dynamic_killed
        return {
            "killed": killed,
            "returncode": 1 if killed else 0,
            "summary": "stub",
            "error": None,
        }

    return fake_run


# ── 1. 카탈로그 계약 ─────────────────────────────────────────────────────────
def test_catalog_has_12_mutants_covering_four_quadrants() -> None:
    assert len(MC.MUTANTS) == 12
    assert len({m.id for m in MC.MUTANTS}) == 12
    assert len({m.file for m in MC.MUTANTS}) == 12
    assert len({m.test for m in MC.MUTANTS}) == 12
    counts = Counter(m.quadrant for m in MC.MUTANTS)
    assert counts == {
        "static_only": 5, "dynamic_only": 4, "both": 2, "neither": 1,
    }
    for mutant in MC.MUTANTS:
        assert mutant.quadrant in MC.QUADRANTS
        assert (MC.SAMPLE_DIR / mutant.file).is_file()
        assert (MC.SAMPLE_DIR / mutant.test).is_file()
        assert mutant.expected_dynamic_killed == (
            mutant.quadrant in ("both", "dynamic_only")
        )
        # 정적 검출 기대(static_only·both)면 규칙 ID 가 있어야 하고,
        # 정적 clean 기대(dynamic_only·neither)면 비어 있어야 한다
        assert bool(mutant.expected_static_rules) == mutant.static_expected
        for tool, rules in mutant.expected_static_rules:
            assert tool in TOOLS
            assert len(rules) >= 1


def test_samples_carry_no_suppression_directives() -> None:
    """표본·테스트 파일에는 억제 주석(noqa·nosec·type: ignore)이 없어야 한다."""
    for mutant in MC.MUTANTS:
        for name in (mutant.file, mutant.test):
            text = (MC.SAMPLE_DIR / name).read_text(encoding="utf-8")
            assert "noqa" not in text, name
            assert "nosec" not in text, name
            assert "type: ignore" not in text, name


def test_classify_four_quadrants() -> None:
    assert MC.classify(True, True) == "both"
    assert MC.classify(True, False) == "static_only"
    assert MC.classify(False, True) == "dynamic_only"
    assert MC.classify(False, False) == "neither"


# ── 2. evaluate_mutant 판정 ──────────────────────────────────────────────────
def test_evaluate_mutant_matches_expectations_with_stubs() -> None:
    for mutant in MC.MUTANTS:
        row = MC.evaluate_mutant(
            mutant, static_scanner=_scanner(), dynamic_runner=_dynamic()
        )
        assert row["ok"] is True, mutant.id
        assert row["quadrant"] == mutant.quadrant
        assert row["quadrant_ok"] is True
        assert row["static_ok"] is True
        assert row["dynamic_ok"] is True
        assert row["missing_rules"] == {}


def test_evaluate_mutant_fails_when_static_hit_changes_quadrant() -> None:
    mutant = next(m for m in MC.MUTANTS if m.id == "M01")
    row = MC.evaluate_mutant(
        mutant,
        static_scanner=_scanner({"m01_off_by_one.py": {"ruff": ["F401"]}}),
        dynamic_runner=_dynamic(),
    )
    assert row["quadrant"] == "both"
    assert row["quadrant_ok"] is False
    assert row["ok"] is False


def test_evaluate_mutant_requires_expected_static_rule_ids() -> None:
    mutant = next(m for m in MC.MUTANTS if m.id == "M05")
    row = MC.evaluate_mutant(
        mutant,
        static_scanner=_scanner({"m05_iterable_index.py": {"mypy": ["arg-type"]}}),
        dynamic_runner=_dynamic(),
    )
    assert row["static_ok"] is False
    assert row["missing_rules"] == {"mypy": ["index"]}
    assert row["ok"] is False


def test_evaluate_mutant_requires_clean_static_for_dynamic_only() -> None:
    mutant = next(m for m in MC.MUTANTS if m.id == "M01")
    row = MC.evaluate_mutant(
        mutant,
        static_scanner=_scanner({"m01_off_by_one.py": {"bandit": ["B101"]}}),
        dynamic_runner=_dynamic(),
    )
    assert row["static_ok"] is False
    assert row["quadrant"] == "both"
    assert row["ok"] is False


def test_evaluate_mutant_fails_on_dynamic_mismatch_and_runner_error() -> None:
    mutant = next(m for m in MC.MUTANTS if m.id == "M02")
    survived = MC.evaluate_mutant(
        mutant,
        static_scanner=_scanner(),
        dynamic_runner=_dynamic({"test_m02_sign_flip.py": False}),
    )
    assert survived["quadrant"] == "neither"
    assert survived["dynamic_ok"] is False
    assert survived["ok"] is False

    def error_run(test_path: Path) -> dict[str, Any]:
        return {
            "killed": False, "returncode": 4, "summary": "",
            "error": "pytest exited 4",
        }

    errored = MC.evaluate_mutant(
        mutant, static_scanner=_scanner(), dynamic_runner=error_run
    )
    assert errored["dynamic_ok"] is False
    assert errored["ok"] is False


# ── 3. CLI(스텁) ─────────────────────────────────────────────────────────────
def test_main_with_stubs_passes_and_writes_json_and_md(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setattr(MC, "collect_environment", _stub_environment)
    monkeypatch.setattr(MC, "scan_static", _scanner())
    monkeypatch.setattr(MC, "run_dynamic_test", _dynamic())
    out = tmp_path / "mutation-compare.json"
    md = tmp_path / "mutation-compare.md"
    assert MC.main(["--json", str(out), "--md", str(md)]) == 0
    payload = json.loads(out.read_text(encoding="utf-8"))
    assert payload["ok"] is True
    assert payload["matrix"] == EXPECTED_MATRIX
    assert payload["expected_matrix"] == EXPECTED_MATRIX
    assert len(payload["mutants"]) == 12
    text = md.read_text(encoding="utf-8")
    assert "정적 vs 동적(뮤테이션) 검출 비교 — PASS" in text
    assert "| 뮤턴트 수 | 5 | 4 | 2 | 1 | 12 |" in text
    assert "static_only" in text and "neither" in text

    # 한 뮤턴트라도 어긋나면 FAIL(종료 코드 1)
    monkeypatch.setattr(
        MC, "scan_static", _scanner({"m01_off_by_one.py": {"ruff": ["F401"]}})
    )
    assert MC.main(["--json", str(out)]) == 1
    payload = json.loads(out.read_text(encoding="utf-8"))
    assert payload["ok"] is False
    assert payload["matrix"]["both"] == 3


def test_main_returns_2_when_tool_or_pytest_missing(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    env = _stub_environment()
    env["tools"]["ruff"] = None
    monkeypatch.setattr(MC, "collect_environment", lambda: env)
    assert MC.main(["--json", str(tmp_path / "a.json")]) == 2

    no_pytest = _stub_environment()
    no_pytest["pytest"] = None
    monkeypatch.setattr(MC, "collect_environment", lambda: no_pytest)
    assert MC.main(["--json", str(tmp_path / "b.json")]) == 2


_TOOLS_PRESENT = all(G.resolve_tool(name) is not None for name in TOOLS)


@pytest.mark.skipif(not _TOOLS_PRESENT, reason="ruff·mypy·bandit 이 PATH 에 없다")
def test_mutation_compare_runs_end_to_end_with_real_tools(tmp_path: Path) -> None:
    out = tmp_path / "mutation-compare.json"
    assert MC.main(["--json", str(out)]) == 0
    payload = json.loads(out.read_text(encoding="utf-8"))
    assert payload["ok"] is True
    assert payload["matrix"] == EXPECTED_MATRIX
    for row in payload["mutants"]:
        assert row["ok"] is True, row["id"]
        assert row["quadrant"] == row["expected_quadrant"]
