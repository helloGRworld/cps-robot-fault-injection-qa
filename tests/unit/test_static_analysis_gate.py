"""정적 분석 CI 게이트 — 파서·기대 검출 행렬·샘플 파일 단위 테스트.

외부 도구(cppcheck·ruff·mypy·bandit) 없이도 파싱·판정 로직과 샘플 계약을 검증한다.
도구가 PATH 에 있으면 실제 엄격 게이트를 한 번 돌리는 통합 테스트가 함께 실행되고,
없으면(예: 일반 pytest CI) 그 테스트만 skip 된다.
"""

from __future__ import annotations

import json
import shutil
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any

import pytest

from experiments.static_analysis import gate_static as G

BUGGY_C = G.C_DIR / "buggy_samples.c"
FIXED_C = G.C_DIR / "fixed_samples.c"
BUGGY_PY = G.PY_DIR / "buggy_samples.py"
FIXED_PY = G.PY_DIR / "fixed_samples.py"

CPPCHECK_XML_SAMPLE = """<?xml version="1.0" encoding="UTF-8"?>
<results version="2">
    <cppcheck version="2.22.0"/>
    <errors>
        <error id="nullPointer" severity="warning" msg="Possible null pointer dereference: ptr" cwe="476">
            <location file="buggy_samples.c" line="17" column="13"/>
            <location file="buggy_samples.c" line="14" column="9" info="Assuming condition is false"/>
        </error>
        <error id="memleak" severity="error" msg="Memory leak: buf" cwe="401">
            <location file="buggy_samples.c" line="61" column="5"/>
        </error>
    </errors>
</results>
"""

RUFF_JSON_SAMPLE = json.dumps(
    [
        {
            "code": "F401",
            "message": "`os` imported but unused",
            "filename": "buggy_samples.py",
            "location": {"row": 7, "column": 8},
        },
        {
            "code": "S602",
            "message": "`subprocess` call with `shell=True` identified, security issue",
            "filename": "buggy_samples.py",
            "location": {"row": 21, "column": 12},
        },
    ]
)

MYPY_JSONL_SAMPLE = "\n".join(
    [
        '{"file": "buggy_samples.py", "line": 10, "column": 38, "message": '
        '"Missing type arguments for generic type \\"dict\\"", "code": "type-arg", "severity": "error"}',
        '{"file": "buggy_samples.py", "line": 57, "column": 4, "message": '
        '"Incompatible return value type", "code": "return-value", "severity": "error"}',
        "Success: no issues found in 1 source file",
    ]
)

BANDIT_JSON_SAMPLE = "Running bandit...\n" + json.dumps(
    {
        "results": [
            {
                "test_id": "B105",
                "issue_severity": "LOW",
                "issue_confidence": "MEDIUM",
                "filename": "buggy_samples.py",
                "line_number": 34,
                "issue_text": "Possible hardcoded password",
            },
            {
                "test_id": "B602",
                "issue_severity": "HIGH",
                "issue_confidence": "HIGH",
                "filename": "buggy_samples.py",
                "line_number": 21,
                "issue_text": "subprocess call with shell=True",
            },
        ]
    }
)


def _finding(tool: str, rule: str, line: int = 1) -> G.Finding:
    return G.Finding(
        tool=tool, rule=rule, severity="error", file="sample", line=line, message=rule
    )


def _findings(tool: str, rules: Sequence[str]) -> list[G.Finding]:
    return [_finding(tool, rule, i + 1) for i, rule in enumerate(rules)]


def _stub_env() -> dict[str, Any]:
    return {
        "python": "3.12.0",
        "platform": "test",
        "machine": "x86_64",
        "tools": {name: f"{name} 0.0" for name in G.TOOL_NAMES},
    }


# ── 1. 기대 검출 행렬 계약 ───────────────────────────────────────────────────
def test_required_ids_matrix_shape() -> None:
    assert set(G.REQUIRED_IDS) == set(G.TOOL_NAMES)
    assert len(G.REQUIRED_IDS["cppcheck"]) == 7
    assert len(G.REQUIRED_IDS["ruff"]) == 8
    assert len(G.REQUIRED_IDS["mypy"]) == 5
    assert len(G.REQUIRED_IDS["bandit"]) == 6
    for tool, rules in G.REQUIRED_IDS.items():
        assert len(rules) == len(set(rules)), f"중복 규칙 ID: {tool}"
    assert G.CPPCHECK_ENABLE == "warning,style,performance,portability"
    assert "ANN" in G.RUFF_SELECT_STRICT


# ── 2. 파서 ──────────────────────────────────────────────────────────────────
def test_parse_cppcheck_xml_extracts_id_line_and_cwe() -> None:
    found = G.parse_cppcheck_xml(CPPCHECK_XML_SAMPLE)
    assert [f.rule for f in found] == ["nullPointer", "memleak"]
    assert all(f.tool == "cppcheck" for f in found)
    assert found[0].line == 17 and found[0].cwe == 476
    assert found[0].severity == "warning"
    assert "null pointer" in found[0].message
    assert found[1].line == 61 and found[1].cwe == 401


def test_parse_cppcheck_xml_handles_empty_text() -> None:
    assert G.parse_cppcheck_xml("") == []
    assert G.parse_cppcheck_xml("   \n") == []


def test_parse_ruff_json_extracts_codes_and_rows() -> None:
    found = G.parse_ruff_json(RUFF_JSON_SAMPLE)
    assert [f.rule for f in found] == ["F401", "S602"]
    assert [f.line for f in found] == [7, 21]
    assert all(f.tool == "ruff" for f in found)
    assert G.parse_ruff_json("") == []


def test_parse_mypy_json_lines_skips_non_json_summary() -> None:
    found = G.parse_mypy_json_lines(MYPY_JSONL_SAMPLE)
    assert [f.rule for f in found] == ["type-arg", "return-value"]
    assert [f.line for f in found] == [10, 57]
    assert all(f.tool == "mypy" for f in found)


def test_parse_bandit_json_handles_leading_text_and_severity() -> None:
    found = G.parse_bandit_json(BANDIT_JSON_SAMPLE)
    assert [f.rule for f in found] == ["B105", "B602"]
    assert [f.severity for f in found] == ["low", "high"]
    assert [f.line for f in found] == [34, 21]
    assert G.parse_bandit_json("no json here") == []


# ── 3. 게이트 판정 ───────────────────────────────────────────────────────────
def test_evaluate_tool_passes_when_required_present_and_fixed_zero() -> None:
    rules = G.REQUIRED_IDS["cppcheck"]
    buggy = _findings("cppcheck", [*rules, rules[0]])
    row = G.evaluate_tool("cppcheck", buggy, [], rules)
    assert row["ok"] is True
    assert row["buggy_total"] == len(rules) + 1
    assert row["missing_ids"] == []
    assert row["fixed_total"] == 0
    assert row["buggy_by_id"][rules[0]] == 2


def test_evaluate_tool_fails_on_missing_required_id() -> None:
    rules = G.REQUIRED_IDS["ruff"]
    row = G.evaluate_tool("ruff", _findings("ruff", rules[:-1]), [], rules)
    assert row["ok"] is False
    assert row["missing_ids"] == [rules[-1]]


def test_evaluate_tool_fails_when_fixed_has_finding() -> None:
    rules = G.REQUIRED_IDS["mypy"]
    buggy = _findings("mypy", rules)
    fixed = [_finding("mypy", "return-value", line=3)]
    row = G.evaluate_tool("mypy", buggy, fixed, rules)
    assert row["ok"] is False
    assert row["fixed_total"] == 1
    assert row["fixed_ids"] == ["return-value"]


def test_count_by_sorts_and_counts() -> None:
    counts = G.count_by(
        [_finding("ruff", "F841"), _finding("ruff", "F401"), _finding("ruff", "F401")]
    )
    assert counts == {"F401": 2, "F841": 1}
    assert list(counts) == ["F401", "F841"]


def test_evaluate_self_passes_only_when_all_tools_clean() -> None:
    clean = G.evaluate_self([], [], [])
    assert clean["ok"] is True
    dirty = G.evaluate_self([], [_finding("mypy", "assignment")], [])
    assert dirty["ok"] is False
    assert dirty["mypy"]["by_id"] == {"assignment": 1}


# ── 4. 샘플 파일 계약 ────────────────────────────────────────────────────────
def test_buggy_c_expect_markers_cover_required_ids() -> None:
    text = BUGGY_C.read_text(encoding="utf-8")
    for rule in G.REQUIRED_IDS["cppcheck"]:
        assert f"expect: {rule}" in text, f"cppcheck {rule} expect 주석 누락"
    assert text.count("/* expect:") >= 7
    assert "NULL" in text and "malloc" in text


def test_buggy_py_expect_markers_cover_required_ids() -> None:
    text = BUGGY_PY.read_text(encoding="utf-8")
    markers = " ".join(line for line in text.splitlines() if "expect:" in line)
    for tool in ("ruff", "mypy", "bandit"):
        for rule in G.REQUIRED_IDS[tool]:
            assert rule in markers, f"{tool} {rule} expect 주석 누락"


def test_fixed_c_has_justified_suppression_example() -> None:
    text = FIXED_C.read_text(encoding="utf-8")
    check = G.check_suppression_example(text)
    assert check["ok"] is True
    assert (
        check["hits"]
        and check["hits"][0]["marker"] == "cppcheck-suppress unreadVariable"
    )
    assert "사유:" in text


def test_check_suppression_example_rejects_marker_without_reason() -> None:
    bad = "void f(void) {\n    // cppcheck-suppress unreadVariable\n    volatile int x = 0;\n}\n"
    check = G.check_suppression_example(bad)
    assert check["ok"] is False
    assert check["hits"][0]["has_reason"] is False


def test_fixed_py_has_justified_nosec_and_noqa_suppression() -> None:
    text = FIXED_PY.read_text(encoding="utf-8")
    assert "# nosec B404" in text and "사유:" in text
    assert "# nosec B603" in text and "# noqa: S603" in text


def test_fixed_samples_have_no_expect_markers() -> None:
    assert "expect:" not in FIXED_C.read_text(encoding="utf-8")
    assert "expect:" not in FIXED_PY.read_text(encoding="utf-8")


# ── 5. 진입점·도구 부재 처리 (스텁) ──────────────────────────────────────────
def test_main_returns_2_when_tools_missing(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    env = _stub_env()
    env["tools"] = {name: None for name in G.TOOL_NAMES}
    monkeypatch.setattr(G, "collect_environment", lambda: env)
    assert G.main(["--json", str(tmp_path / "run.json")]) == 2
    assert not (tmp_path / "run.json").exists()


def _patch_scanners(
    monkeypatch: pytest.MonkeyPatch,
    strict_ok: bool = True,
) -> None:
    def fake_cpp(path: Path) -> list[G.Finding]:
        if FIXED_C in path.parents or path == FIXED_C:
            return []
        return _findings("cppcheck", G.REQUIRED_IDS["cppcheck"])

    def fake_py(tool: str) -> Callable[[Path], list[G.Finding]]:
        def scanner(path: Path) -> list[G.Finding]:
            if path in (FIXED_PY, G.SELF):
                return []
            rules = list(G.REQUIRED_IDS[tool])
            if not strict_ok and tool == "cppcheck":
                rules = []
            return _findings(tool, rules)

        return scanner

    def fake_mypy(path: Path, strict: bool = True) -> list[G.Finding]:
        if path in (FIXED_PY, G.SELF):
            return []
        return _findings("mypy", G.REQUIRED_IDS["mypy"])

    monkeypatch.setattr(G, "collect_environment", _stub_env)
    monkeypatch.setattr(G, "scan_cppcheck", fake_cpp)
    monkeypatch.setattr(G, "scan_ruff", fake_py("ruff"))
    monkeypatch.setattr(G, "scan_mypy", fake_mypy)
    monkeypatch.setattr(G, "scan_bandit", fake_py("bandit"))


def test_main_strict_pass_writes_ok_json(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    _patch_scanners(monkeypatch, strict_ok=True)
    out = tmp_path / "run.json"
    md = tmp_path / "summary.md"
    assert G.main(["--json", str(out), "--md", str(md)]) == 0
    payload = json.loads(out.read_text(encoding="utf-8"))
    assert payload["ok"] is True
    assert payload["strict"]["ok"] is True
    assert payload["strict"]["tools"]["cppcheck"]["buggy_total"] == 7
    assert payload["strict"]["self"]["ok"] is True
    assert "PASS" in md.read_text(encoding="utf-8")


def test_main_strict_fail_returns_1(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    _patch_scanners(monkeypatch, strict_ok=True)
    # cppcheck 만 버그본 검출 0건으로 바꿔 전체 게이트를 실패시킨다.
    monkeypatch.setattr(G, "scan_cppcheck", lambda path: [])
    out = tmp_path / "run.json"
    assert G.main(["--json", str(out)]) == 1
    payload = json.loads(out.read_text(encoding="utf-8"))
    assert payload["ok"] is False
    assert payload["strict"]["tools"]["cppcheck"]["ok"] is False
    assert payload["strict"]["tools"]["ruff"]["ok"] is True


def test_main_repo_only_does_not_fail_on_tool_error(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    env = _stub_env()
    monkeypatch.setattr(G, "collect_environment", lambda: env)
    fake_repo = {
        "ruff": {
            "ok": False,
            "error": "boom",
            "total": 0,
            "by_id": {},
            "files": 0,
            "seconds": 0.0,
        },
        "bandit": {
            "ok": True,
            "total": 3,
            "by_id": {"B101": 3},
            "files": 1,
            "seconds": 0.01,
        },
    }
    monkeypatch.setattr(G, "run_repo_report", lambda: fake_repo)
    out = tmp_path / "repo.json"
    assert G.main(["--repo-only", "--json", str(out)]) == 0
    payload = json.loads(out.read_text(encoding="utf-8"))
    assert "strict" not in payload
    assert payload["repo"]["bandit"]["total"] == 3
    assert payload["ok"] is True


def test_resolve_tool_returns_none_when_missing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(shutil, "which", lambda name: None)
    from subprocess import CompletedProcess

    monkeypatch.setattr(
        G,
        "_run",
        lambda *a, **k: CompletedProcess(args=[], returncode=1, stdout="", stderr=""),
    )
    assert G.resolve_tool("cppcheck") is None


# ── 6. 통합(도구가 PATH 에 있을 때만) ────────────────────────────────────────
_TOOLS_PRESENT = all(G.resolve_tool(name) is not None for name in G.TOOL_NAMES)


@pytest.mark.skipif(
    not _TOOLS_PRESENT, reason="정적 분석 도구가 PATH 에 없다(일반 pytest CI)"
)
def test_strict_gate_runs_end_to_end_with_real_tools(tmp_path: Path) -> None:
    out = tmp_path / "run.json"
    assert G.main(["--json", str(out)]) == 0
    payload = json.loads(out.read_text(encoding="utf-8"))
    strict = payload["strict"]
    assert strict["ok"] is True
    for tool in G.TOOL_NAMES:
        row = strict["tools"][tool]
        assert row["missing_ids"] == []
        assert row["fixed_total"] == 0
        assert row["buggy_total"] >= len(G.REQUIRED_IDS[tool])
    assert payload["environment"]["tools"]["cppcheck"]
