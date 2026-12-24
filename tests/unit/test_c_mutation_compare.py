"""C 뮤턴트 쌍둥이 — 정적 vs 동적 검출 비교 계약 — 정적 분석 QA #6.

뮤턴트 10종 카탈로그(4사분면 분포) · 억제 주석 없는 표본 · classify 4칸 ·
sanitizer 선택(프로브 폴백) · evaluate_mutant 판정 · 스텁 CLI(PASS/FAIL/도구 없음) ·
실도구 통합을 본다.
"""

from __future__ import annotations

import json
from collections import Counter
from pathlib import Path
from typing import Any

import pytest

from experiments.static_analysis import c_mutation_compare as C
from experiments.static_analysis import gate_static as G

EXPECTED_MATRIX = {
    "both": 4, "static_only": 3, "dynamic_only": 2, "neither": 1, "total": 10,
}


def _finding(rule: str) -> G.Finding:
    return G.Finding("cppcheck", rule, "warning", "sample", 1, rule)


def _stub_environment(compiler: str | None = "gcc (test) 14.0") -> dict[str, Any]:
    return {
        "python": "3.12.0",
        "platform": "test",
        "machine": "x86_64",
        "tools": {name: f"{name} 0.0" for name in G.TOOL_NAMES},
        "compiler": compiler,
    }


def _scanner(extra: dict[str, list[str]] | None = None) -> Any:
    """기대 정적 규칙을 그대로 내는 가짜 cppcheck 스캐너."""
    by_file = {mutant.file: mutant for mutant in C.MUTANTS}
    extra = extra or {}

    def fake_scan(path: Path) -> list[G.Finding]:
        if path.name in extra:
            return [_finding(rule) for rule in extra[path.name]]
        return [_finding(rule) for rule in by_file[path.name].expected_static_rules]

    return fake_scan


def _dynamic(killed_override: dict[str, bool] | None = None) -> Any:
    """기대 킬/생존을 그대로 내는 가짜 동적 러너."""
    by_file = {mutant.file: mutant for mutant in C.MUTANTS}
    override = killed_override or {}

    def fake_run(source: Path) -> dict[str, Any]:
        if source.name in override:
            killed = override[source.name]
        else:
            killed = by_file[source.name].expected_dynamic_killed
        run = {
            "mode": "plain", "compiled": True, "ran": True,
            "exit_code": 1 if killed else 0, "signal": None, "killed": killed,
            "stdout_tail": "", "stderr_tail": "", "error": None,
        }
        return {
            "killed": killed,
            "sanitizer_mode": "undefined",
            "runs": [run, dict(run, mode="undefined")],
            "plain": run,
            "sanitized": dict(run, mode="undefined"),
            "error": None,
        }

    return fake_run


# ── 1. 카탈로그 계약 ─────────────────────────────────────────────────────────
def test_catalog_has_10_mutants_covering_four_quadrants() -> None:
    assert len(C.MUTANTS) == 10
    assert len({m.id for m in C.MUTANTS}) == 10
    assert len({m.file for m in C.MUTANTS}) == 10
    counts = Counter(m.quadrant for m in C.MUTANTS)
    assert counts == {
        "both": 4, "static_only": 3, "dynamic_only": 2, "neither": 1,
    }
    for mutant in C.MUTANTS:
        assert mutant.quadrant in C.QUADRANTS
        assert (C.SAMPLE_DIR / mutant.file).is_file()
        assert mutant.expected_dynamic_killed == (
            mutant.quadrant in ("both", "dynamic_only")
        )
        assert bool(mutant.expected_static_rules) == mutant.static_expected


def test_samples_carry_no_suppression_directives() -> None:
    """표본 파일에는 cppcheck 억제 주석이 없어야 한다."""
    for mutant in C.MUTANTS:
        text = (C.SAMPLE_DIR / mutant.file).read_text(encoding="utf-8")
        assert "cppcheck-suppress" not in text, mutant.file


def test_classify_four_quadrants() -> None:
    assert C.classify(True, True) == "both"
    assert C.classify(True, False) == "static_only"
    assert C.classify(False, True) == "dynamic_only"
    assert C.classify(False, False) == "neither"


# ── 2. sanitizer 선택(프로브 폴백) ───────────────────────────────────────────
def test_select_sanitizer_falls_back_to_undefined(tmp_path: Path) -> None:
    seen: list[str] = []

    def probe(mode: str) -> bool:
        seen.append(mode)
        return mode == "undefined"

    result = C.select_sanitizer(["gcc"], tmp_path, probe=probe)
    assert result["mode"] == "undefined"
    assert seen == ["address,undefined", "undefined"]
    assert result["attempts"] == [
        {"mode": "address,undefined", "ok": False},
        {"mode": "undefined", "ok": True},
    ]


def test_select_sanitizer_falls_back_to_none_and_probe_errors(tmp_path: Path) -> None:
    def raising_probe(mode: str) -> bool:
        raise OSError("no sanitizer runtime")

    result = C.select_sanitizer(["gcc"], tmp_path, probe=raising_probe)
    assert result["mode"] == ""
    assert result["attempts"] == [
        {"mode": "address,undefined", "ok": False},
        {"mode": "undefined", "ok": False},
        {"mode": "none", "ok": True},
    ]


def test_sanitizer_flags() -> None:
    assert C.sanitizer_flags("") == []
    flags = C.sanitizer_flags("address,undefined")
    assert "-fsanitize=address,undefined" in flags
    assert "-fno-sanitize-recover=all" in flags
    assert C.sanitizer_flags("undefined")[0] == "-fsanitize=undefined"


# ── 3. evaluate_mutant 판정 ──────────────────────────────────────────────────
def test_evaluate_mutant_matches_expectations_with_stubs() -> None:
    for mutant in C.MUTANTS:
        row = C.evaluate_mutant(
            mutant, static_scanner=_scanner(), dynamic_runner=_dynamic()
        )
        assert row["ok"] is True, mutant.id
        assert row["quadrant"] == mutant.quadrant
        assert row["quadrant_ok"] is True
        assert row["static_ok"] is True
        assert row["dynamic_ok"] is True
        assert row["missing_rules"] == []


def test_evaluate_mutant_fails_when_static_hit_changes_quadrant() -> None:
    mutant = next(m for m in C.MUTANTS if m.id == "C01")
    row = C.evaluate_mutant(
        mutant,
        static_scanner=_scanner({"c01_off_by_one.c": ["unreadVariable"]}),
        dynamic_runner=_dynamic(),
    )
    assert row["quadrant"] == "both"
    assert row["quadrant_ok"] is False
    assert row["ok"] is False


def test_evaluate_mutant_requires_expected_static_rule_ids() -> None:
    mutant = next(m for m in C.MUTANTS if m.id == "C03")
    row = C.evaluate_mutant(
        mutant,
        static_scanner=_scanner({"c03_unused_variable.c": ["memleak"]}),
        dynamic_runner=_dynamic(),
    )
    assert row["static_ok"] is False
    assert row["missing_rules"] == ["unreadVariable"]
    assert row["ok"] is False


def test_evaluate_mutant_requires_clean_static_for_dynamic_only() -> None:
    mutant = next(m for m in C.MUTANTS if m.id == "C02")
    row = C.evaluate_mutant(
        mutant,
        static_scanner=_scanner({"c02_sign_flip.c": ["nullPointer"]}),
        dynamic_runner=_dynamic(),
    )
    assert row["static_ok"] is False
    assert row["quadrant"] == "both"
    assert row["ok"] is False


def test_evaluate_mutant_fails_on_dynamic_mismatch_and_runner_error() -> None:
    mutant = next(m for m in C.MUTANTS if m.id == "C04")
    survived = C.evaluate_mutant(
        mutant,
        static_scanner=_scanner(),
        dynamic_runner=_dynamic({"c04_null_deref.c": False}),
    )
    assert survived["quadrant"] == "static_only"
    assert survived["dynamic_ok"] is False
    assert survived["ok"] is False

    def error_run(source: Path) -> dict[str, Any]:
        return {
            "killed": False, "sanitizer_mode": "none", "runs": [],
            "plain": {"killed": False}, "sanitized": None,
            "error": "compile failed (1)",
        }

    errored = C.evaluate_mutant(
        mutant, static_scanner=_scanner(), dynamic_runner=error_run
    )
    assert errored["dynamic_ok"] is False
    assert errored["ok"] is False


def test_report_markdown_lists_matrix_and_verdict() -> None:
    rows = [
        C.evaluate_mutant(
            mutant, static_scanner=_scanner(), dynamic_runner=_dynamic()
        )
        for mutant in C.MUTANTS
    ]
    payload = C.build_report(rows, "2026-12-24T00:00:00+00:00", _stub_environment())
    text = C.report_markdown(payload)
    assert "C 뮤턴트 쌍둥이 — 정적(cppcheck) vs 동적(컴파일·실행) — PASS" in text
    assert "| 뮤턴트 수 | 3 | 2 | 4 | 1 | 10 |" in text
    assert "컴파일러: gcc (test) 14.0" in text


# ── 4. CLI(스텁) ─────────────────────────────────────────────────────────────
def test_main_with_stubs_passes_and_writes_json_and_md(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setattr(C, "resolve_compiler", lambda: ["gcc"])
    monkeypatch.setattr(
        C, "collect_environment", lambda compiler=None: _stub_environment()
    )
    monkeypatch.setattr(
        C, "select_sanitizer",
        lambda compiler, workdir: {
            "mode": "undefined",
            "attempts": [{"mode": "address,undefined", "ok": False},
                         {"mode": "undefined", "ok": True}],
        },
    )
    monkeypatch.setattr(C, "scan_static", _scanner())
    monkeypatch.setattr(C, "run_dynamic_c", lambda path, **kwargs: _dynamic()(path))
    out = tmp_path / "c-mutation-compare.json"
    md = tmp_path / "c-mutation-compare.md"
    assert C.main(["--json", str(out), "--md", str(md)]) == 0
    payload = json.loads(out.read_text(encoding="utf-8"))
    assert payload["ok"] is True
    assert payload["matrix"] == EXPECTED_MATRIX
    assert payload["expected_matrix"] == EXPECTED_MATRIX
    assert payload["environment"]["sanitizer"] == "undefined"
    assert len(payload["mutants"]) == 10
    text = md.read_text(encoding="utf-8")
    assert "| 뮤턴트 수 | 3 | 2 | 4 | 1 | 10 |" in text

    monkeypatch.setattr(
        C, "scan_static", _scanner({"c01_off_by_one.c": ["unreadVariable"]})
    )
    assert C.main(["--json", str(out)]) == 1
    payload = json.loads(out.read_text(encoding="utf-8"))
    assert payload["ok"] is False
    assert payload["matrix"]["both"] == 5


def test_main_returns_2_when_tool_or_compiler_missing(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setattr(C, "resolve_compiler", lambda: ["gcc"])
    env = _stub_environment()
    env["tools"]["cppcheck"] = None
    monkeypatch.setattr(C, "collect_environment", lambda compiler=None: env)
    assert C.main(["--json", str(tmp_path / "a.json")]) == 2

    monkeypatch.setattr(C, "resolve_compiler", lambda: None)
    monkeypatch.setattr(
        C, "collect_environment", lambda compiler=None: _stub_environment(None)
    )
    assert C.main(["--json", str(tmp_path / "b.json")]) == 2


_TOOLS_PRESENT = (
    G.resolve_tool("cppcheck") is not None and C.resolve_compiler() is not None
)


@pytest.mark.skipif(
    not _TOOLS_PRESENT, reason="cppcheck 또는 C 컴파일러가 PATH 에 없다"
)
def test_c_mutation_compare_runs_end_to_end_with_real_tools(tmp_path: Path) -> None:
    out = tmp_path / "c-mutation-compare.json"
    assert C.main(["--json", str(out)]) == 0
    payload = json.loads(out.read_text(encoding="utf-8"))
    assert payload["ok"] is True
    assert payload["matrix"] == EXPECTED_MATRIX
    assert payload["environment"]["sanitizer"] in ("address,undefined", "undefined")
    for row in payload["mutants"]:
        assert row["ok"] is True, row["id"]
        assert row["quadrant"] == row["expected_quadrant"]
