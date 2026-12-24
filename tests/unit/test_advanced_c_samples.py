"""cppcheck 심화 C 샘플(advanced_*.c) 게이트 계약 — 정적 분석 QA #3."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from experiments.static_analysis import gate_static as G

ADV_BUGGY = G.C_DIR / "advanced_buggy.c"
ADV_FIXED = G.C_DIR / "advanced_fixed.c"


def _finding(rule: str, line: int = 1) -> G.Finding:
    return G.Finding("cppcheck", rule, "error", "sample", line, rule)


def _stub_env() -> dict[str, Any]:
    return {
        "python": "3.12.0",
        "platform": "test",
        "machine": "x86_64",
        "tools": {name: f"{name} 0.0" for name in G.TOOL_NAMES},
    }


def test_advanced_ids_are_seven_and_disjoint_from_baseline() -> None:
    assert len(G.ADVANCED_CPPCHECK_IDS) == 7
    assert len(set(G.ADVANCED_CPPCHECK_IDS)) == 7
    assert not set(G.ADVANCED_CPPCHECK_IDS) & set(G.REQUIRED_IDS["cppcheck"])


def test_advanced_buggy_expect_markers_cover_ids() -> None:
    text = ADV_BUGGY.read_text(encoding="utf-8")
    for rule in G.ADVANCED_CPPCHECK_IDS:
        assert f"expect: {rule}" in text, f"cppcheck {rule} expect 주석 누락"
    assert text.count("/* expect:") >= 7


def test_advanced_fixed_has_no_expect_markers() -> None:
    text = ADV_FIXED.read_text(encoding="utf-8")
    assert "expect:" not in text
    assert "cppcheck-suppress" not in text


def test_advanced_evaluate_requires_all_ids_and_zero_fixed() -> None:
    buggy = [
        _finding(rule, i + 1) for i, rule in enumerate(G.ADVANCED_CPPCHECK_IDS)
    ]
    ok = G.evaluate_tool("cppcheck", buggy, [], G.ADVANCED_CPPCHECK_IDS)
    assert ok["ok"] is True
    assert ok["buggy_total"] == 7
    assert ok["missing_ids"] == []
    missing = G.evaluate_tool(
        "cppcheck", buggy[:-1], [], G.ADVANCED_CPPCHECK_IDS
    )
    assert missing["ok"] is False
    assert missing["missing_ids"] == [G.ADVANCED_CPPCHECK_IDS[-1]]
    dirty = G.evaluate_tool(
        "cppcheck", buggy, [_finding("pointerSize")], G.ADVANCED_CPPCHECK_IDS
    )
    assert dirty["ok"] is False
    assert dirty["fixed_total"] == 1


def test_main_advanced_only_pass_and_fail(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    def fake_scan(path: Path) -> list[G.Finding]:
        if path == ADV_FIXED:
            return []
        return [
            _finding(rule, i + 1) for i, rule in enumerate(G.ADVANCED_CPPCHECK_IDS)
        ]

    monkeypatch.setattr(G, "collect_environment", _stub_env)
    monkeypatch.setattr(G, "scan_cppcheck", fake_scan)
    out = tmp_path / "advanced.json"
    md = tmp_path / "advanced.md"
    assert G.main(["--advanced-only", "--json", str(out), "--md", str(md)]) == 0
    payload = json.loads(out.read_text(encoding="utf-8"))
    assert payload["ok"] is True
    assert payload["advanced"]["ok"] is True
    assert payload["advanced"]["buggy_total"] == 7
    assert "PASS" in md.read_text(encoding="utf-8")

    monkeypatch.setattr(G, "scan_cppcheck", lambda path: [_finding("doubleFree")])
    assert G.main(["--advanced-only", "--json", str(out)]) == 1
    payload = json.loads(out.read_text(encoding="utf-8"))
    assert payload["advanced"]["ok"] is False


_TOOLS_PRESENT = all(G.resolve_tool(name) is not None for name in G.TOOL_NAMES)


@pytest.mark.skipif(not _TOOLS_PRESENT, reason="정적 분석 도구가 PATH 에 없다")
def test_advanced_gate_runs_end_to_end_with_real_tools(tmp_path: Path) -> None:
    out = tmp_path / "advanced.json"
    assert G.main(["--advanced-only", "--json", str(out)]) == 0
    payload = json.loads(out.read_text(encoding="utf-8"))
    row = payload["advanced"]
    assert row["ok"] is True
    assert row["missing_ids"] == []
    assert row["fixed_total"] == 0
    assert sorted(row["detected_ids"]) == sorted(G.ADVANCED_CPPCHECK_IDS)
