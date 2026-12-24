"""Python 심화 샘플(advanced_*.py) 게이트 계약 — 정적 분석 QA #4.

ID 계약(기존 #1 범주와 겹치지 않는 11종) · expect 마커 · evaluate_tool 판정 ·
--advanced-python-only CLI 스텁 · repo mypy 스캔의 엄격 범위 제외 · 실도구 통합을 본다.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from experiments.static_analysis import gate_static as G

ADV_BUGGY = G.PY_DIR / "advanced_buggy.py"
ADV_FIXED = G.PY_DIR / "advanced_fixed.py"
TOOLS = ("ruff", "mypy", "bandit")


class _Proc:
    """subprocess.CompletedProcess 대신 쓰는 얕은 스텁(테스트 전용)."""

    def __init__(self, stdout: str = "", stderr: str = "", returncode: int = 0) -> None:
        self.stdout = stdout
        self.stderr = stderr
        self.returncode = returncode


def _finding(tool: str, rule: str, line: int = 1) -> G.Finding:
    return G.Finding(tool, rule, "error", "sample", line, rule)


def _stub_env() -> dict[str, Any]:
    return {
        "python": "3.12.0",
        "platform": "test",
        "machine": "x86_64",
        "tools": {name: f"{name} 0.0" for name in G.TOOL_NAMES},
    }


def _ok_scanners(monkeypatch: pytest.MonkeyPatch) -> None:
    """모든 스캐너가 '버그본은 필수 ID 전부 · 수정본은 0건'을 내는 스텁."""

    def fake_ruff(path: Path) -> list[G.Finding]:
        if path == ADV_FIXED:
            return []
        return [_finding("ruff", rule) for rule in G.ADVANCED_PY_REQUIRED_IDS["ruff"]]

    def fake_mypy(path: Path, strict: bool = True) -> list[G.Finding]:
        if path == ADV_FIXED:
            return []
        return [_finding("mypy", rule) for rule in G.ADVANCED_PY_REQUIRED_IDS["mypy"]]

    def fake_bandit(path: Path) -> list[G.Finding]:
        if path == ADV_FIXED:
            return []
        return [
            _finding("bandit", rule) for rule in G.ADVANCED_PY_REQUIRED_IDS["bandit"]
        ]

    monkeypatch.setattr(G, "scan_ruff", fake_ruff)
    monkeypatch.setattr(G, "scan_mypy", fake_mypy)
    monkeypatch.setattr(G, "scan_bandit", fake_bandit)


def test_advanced_py_ids_are_disjoint_from_baseline_and_counted() -> None:
    assert len(G.ADVANCED_PY_REQUIRED_IDS["ruff"]) == 8
    assert len(G.ADVANCED_PY_REQUIRED_IDS["mypy"]) == 5
    assert len(G.ADVANCED_PY_REQUIRED_IDS["bandit"]) == 6
    for tool in TOOLS:
        required = G.ADVANCED_PY_REQUIRED_IDS[tool]
        assert len(set(required)) == len(required)
        assert not set(required) & set(G.REQUIRED_IDS[tool])
    # 보안 6종(os.system·yaml.load·md5·mktemp·except-pass·SQL)은 ruff·bandit 양쪽에 있다
    assert len(G.ADVANCED_PY_TOOLS) == 3
    assert set(G.ADVANCED_PY_TOOLS) == set(TOOLS)


def test_advanced_py_buggy_expect_markers_cover_ids() -> None:
    text = ADV_BUGGY.read_text(encoding="utf-8")
    for tool in TOOLS:
        for rule in G.ADVANCED_PY_REQUIRED_IDS[tool]:
            assert f"{tool} {rule}" in text, f"{tool} {rule} expect 주석 누락"
    assert text.count("# expect:") >= 11


def test_advanced_py_fixed_has_no_expect_markers() -> None:
    text = ADV_FIXED.read_text(encoding="utf-8")
    assert "expect:" not in text
    # 정당한 억제는 subprocess 3건(S603·B404·B603)뿐이고 사유가 붙어 있다
    assert text.count("# nosec") == 2
    assert text.count("# noqa: S603") == 1
    assert "사유:" in text


def test_advanced_py_evaluate_requires_all_ids_and_zero_fixed() -> None:
    for tool in TOOLS:
        required = G.ADVANCED_PY_REQUIRED_IDS[tool]
        buggy = [_finding(tool, rule, i + 1) for i, rule in enumerate(required)]
        ok = G.evaluate_tool(tool, buggy, [], required)
        assert ok["ok"] is True
        assert ok["missing_ids"] == []
        missing = G.evaluate_tool(tool, buggy[:-1], [], required)
        assert missing["ok"] is False
        assert missing["missing_ids"] == [required[-1]]
        dirty = G.evaluate_tool(tool, buggy, [_finding(tool, required[0])], required)
        assert dirty["ok"] is False
        assert dirty["fixed_total"] == 1


def test_main_advanced_python_only_pass_and_fail(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    def no_cppcheck(path: Path) -> list[G.Finding]:
        raise AssertionError("--advanced-python-only 는 cppcheck 를 돌리면 안 된다")

    monkeypatch.setattr(G, "collect_environment", _stub_env)
    monkeypatch.setattr(G, "scan_cppcheck", no_cppcheck)
    _ok_scanners(monkeypatch)
    out = tmp_path / "advanced-python.json"
    md = tmp_path / "advanced-python.md"
    assert G.main(
        ["--advanced-python-only", "--json", str(out), "--md", str(md)]
    ) == 0
    payload = json.loads(out.read_text(encoding="utf-8"))
    assert payload["ok"] is True
    row = payload["advanced_python"]
    assert row["ok"] is True
    assert {tool: row["tools"][tool]["buggy_total"] for tool in TOOLS} == {
        "ruff": 8, "mypy": 5, "bandit": 6,
    }
    assert "PASS" in md.read_text(encoding="utf-8")
    assert "Python 심화 결함 샘플 게이트" in md.read_text(encoding="utf-8")

    monkeypatch.setattr(
        G, "scan_bandit", lambda path: [_finding("bandit", "B605")]
    )
    assert G.main(["--advanced-python-only", "--json", str(out)]) == 1
    payload = json.loads(out.read_text(encoding="utf-8"))
    assert payload["advanced_python"]["ok"] is False
    assert payload["advanced_python"]["tools"]["bandit"]["missing_ids"]


def test_scan_mypy_repo_excludes_strict_scope(monkeypatch: pytest.MonkeyPatch) -> None:
    captured: dict[str, Any] = {}

    def fake_run(
        cmd: list[str] | tuple[str, ...], cwd: Path | None = None, timeout: int = 300
    ) -> _Proc:
        captured["cmd"] = list(cmd)
        return _Proc()

    monkeypatch.setattr(G, "resolve_tool", lambda name: ["mypy"])
    monkeypatch.setattr(G, "_run", fake_run)
    assert G.scan_mypy_repo() == []
    cmd = list(captured["cmd"])
    assert "--exclude" in cmd
    assert cmd[cmd.index("--exclude") + 1] == "experiments/static_analysis"
    assert cmd[-3:] == list(G.REPO_PY_TARGETS)


_TOOLS_PRESENT = all(G.resolve_tool(name) is not None for name in TOOLS)


@pytest.mark.skipif(not _TOOLS_PRESENT, reason="ruff·mypy·bandit 이 PATH 에 없다")
def test_advanced_python_gate_runs_end_to_end_with_real_tools(tmp_path: Path) -> None:
    out = tmp_path / "advanced-python.json"
    assert G.main(["--advanced-python-only", "--json", str(out)]) == 0
    payload = json.loads(out.read_text(encoding="utf-8"))
    row = payload["advanced_python"]
    assert row["ok"] is True
    for tool in TOOLS:
        item = row["tools"][tool]
        required = G.ADVANCED_PY_REQUIRED_IDS[tool]
        assert item["missing_ids"] == []
        assert item["fixed_total"] == 0
        assert sorted(item["detected_ids"]) == sorted(required)
        assert item["buggy_total"] == len(required)
