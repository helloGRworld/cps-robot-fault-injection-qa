"""cppcheck --addon=misra 참고 매핑 프로브 단위 테스트 — 정적 분석 QA #4.

출력 파서 · 애드온 부재 감지 · 스텁 프로브 · CLI · 실 cppcheck 통합을 본다.
애드온이 있는 cppcheck 와 없는 cppcheck 를 모두 허용한다.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from experiments.static_analysis import gate_static as GS
from experiments.static_analysis import misra_probe as M


class _Proc:
    """subprocess.CompletedProcess 대신 쓰는 얕은 스텁(테스트 전용)."""

    def __init__(self, stdout: str = "", stderr: str = "", returncode: int = 0) -> None:
        self.stdout = stdout
        self.stderr = stderr
        self.returncode = returncode

SAMPLE_OUTPUT = "\n".join([
    "Checking experiments/static_analysis/c_samples/fixed_samples.c ...",
    "experiments/static_analysis/c_samples/fixed_samples.c:14:style:misra-c2012-8.4:"
    "misra violation (use --rule-texts=<file> to get proper output):0",
    "experiments/static_analysis/c_samples/fixed_samples.c:16:style:misra-c2012-14.4:"
    "misra violation (use --rule-texts=<file> to get proper output):0",
    "experiments/static_analysis/c_samples/fixed_samples.c:10:style:misra-c2012-8.4:"
    "misra violation (use --rule-texts=<file> to get proper output):0",
    "experiments/static_analysis/c_samples/fixed_samples.c:50:warning:nullPointer:"
    "Possible null pointer dereference:cwe=476",
])


def test_parse_misra_lines_keeps_only_misra_ids() -> None:
    found = M.parse_misra_lines(SAMPLE_OUTPUT)
    assert [(f["rule"], f["line"], f["severity"]) for f in found] == [
        ("misra-c2012-8.4", 14, "style"),
        ("misra-c2012-14.4", 16, "style"),
        ("misra-c2012-8.4", 10, "style"),
    ]
    assert found[0]["cwe"] == 0
    assert found[0]["message"].startswith("misra violation")


def test_addon_missing_reason_detects_cppcheck_error_lines() -> None:
    assert M.addon_missing_reason("Did not find addon misra.py") == (
        "Did not find addon misra.py"
    )
    assert (
        M.addon_missing_reason("Failed to execute addon 'misra'") is not None
    )
    assert M.addon_missing_reason(SAMPLE_OUTPUT) is None


def test_probe_file_with_stub_cppcheck(monkeypatch: pytest.MonkeyPatch) -> None:
    captured: dict[str, Any] = {}

    def fake_run(
        cmd: list[str] | tuple[str, ...], cwd: Path | None = None, timeout: int = 300
    ) -> _Proc:
        captured["cmd"] = list(cmd)
        return _Proc(stdout=SAMPLE_OUTPUT)

    monkeypatch.setattr(GS, "resolve_tool", lambda name: ["cppcheck"])
    monkeypatch.setattr(GS, "_run", fake_run)
    row = M.probe_file(GS.C_DIR / "fixed_samples.c")
    assert "--addon=misra" in captured["cmd"]
    assert row["addon_available"] is True
    assert row["addon_error"] is None
    assert row["findings_total"] == 3
    assert row["distinct_rules"] == 2
    assert row["by_rule"] == {"misra-c2012-8.4": 2, "misra-c2012-14.4": 1}
    assert row["file"].endswith("c_samples/fixed_samples.c")
    assert row["message_sample"].startswith("misra violation")


def test_probe_file_records_missing_addon_as_limitation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def fake_run(
        cmd: list[str] | tuple[str, ...], cwd: Path | None = None, timeout: int = 300
    ) -> _Proc:
        return _Proc(stderr="Did not find addon misra.py\n")

    monkeypatch.setattr(GS, "resolve_tool", lambda name: ["cppcheck"])
    monkeypatch.setattr(GS, "_run", fake_run)
    row = M.probe_file(GS.C_DIR / "fixed_samples.c")
    assert row["addon_available"] is False
    assert row["addon_error"] == "Did not find addon misra.py"
    assert row["findings_total"] == 0
    assert row["by_rule"] == {}


def test_probe_targets_aggregates_totals(monkeypatch: pytest.MonkeyPatch) -> None:
    rows = {
        "fixed_samples.c": {
            "file": "a/fixed_samples.c", "addon_available": True, "addon_error": None,
            "findings_total": 2, "distinct_rules": 2,
            "by_rule": {"misra-c2012-8.4": 1, "misra-c2012-15.5": 1},
            "message_sample": "misra violation",
        },
        "advanced_fixed.c": {
            "file": "a/advanced_fixed.c", "addon_available": True, "addon_error": None,
            "findings_total": 1, "distinct_rules": 1,
            "by_rule": {"misra-c2012-8.4": 1},
            "message_sample": "misra violation",
        },
    }

    def fake_probe(path: Path, timeout: int = 300) -> dict[str, Any]:
        return rows[path.name]

    monkeypatch.setattr(GS, "tool_version", lambda name: "Cppcheck 0.0")
    monkeypatch.setattr(M, "probe_file", fake_probe)
    payload = M.probe_targets(
        [GS.C_DIR / "fixed_samples.c", GS.C_DIR / "advanced_fixed.c"]
    )
    assert payload["addon_available"] is True
    assert payload["addon_error"] is None
    assert payload["rule_texts"]["provided"] is False
    assert payload["totals"]["findings_total"] == 3
    assert payload["totals"]["distinct_rules"] == 2
    assert payload["totals"]["by_rule"] == {
        "misra-c2012-8.4": 2, "misra-c2012-15.5": 1,
    }
    md = M.probe_markdown(payload)
    assert "참고 매핑 (정보성 · 인증 아님)" in md
    assert "인증도 규칙별 준수 판정도 아니다" in md
    assert "fixed_samples.c" in md and "advanced_fixed.c" in md


def test_probe_markdown_shows_addon_error_when_unavailable() -> None:
    payload: dict[str, Any] = {
        "cppcheck_version": "Cppcheck 0.0",
        "addon_available": False,
        "addon_error": "Did not find addon misra.py",
        "notice": M.NOTICE,
        "targets": [],
        "totals": {"findings_total": 0, "distinct_rules": 0, "by_rule": {}},
    }
    md = M.probe_markdown(payload)
    assert "애드온 사용 가능: 아니오" in md
    assert "Did not find addon misra.py" in md
    assert "| 대상 |" not in md


def test_cli_returns_2_without_cppcheck(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setattr(GS, "resolve_tool", lambda name: None)
    assert M.main(["--json", str(tmp_path / "never.json")]) == 2


def test_cli_writes_json_and_md_with_stub_tool(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    def fake_run(
        cmd: list[str] | tuple[str, ...], cwd: Path | None = None, timeout: int = 300
    ) -> _Proc:
        return _Proc(stdout=SAMPLE_OUTPUT)

    monkeypatch.setattr(GS, "resolve_tool", lambda name: ["cppcheck"])
    monkeypatch.setattr(GS, "_run", fake_run)
    monkeypatch.setattr(GS, "tool_version", lambda name: "Cppcheck 0.0")
    out = tmp_path / "misra.json"
    md = tmp_path / "misra.md"
    args = ["--json", str(out), "--md", str(md), "--target", "fixed_samples.c"]
    assert M.main(args) == 0
    payload = json.loads(out.read_text(encoding="utf-8"))
    assert payload["addon_available"] is True
    assert payload["totals"]["findings_total"] == 3
    assert len(payload["targets"]) == 1
    assert "참고 매핑" in md.read_text(encoding="utf-8")


_CPPCHECK = GS.resolve_tool("cppcheck") is not None


@pytest.mark.skipif(not _CPPCHECK, reason="cppcheck 이 PATH 에 없다")
def test_real_cppcheck_misra_probe_is_honest_about_addon() -> None:
    payload = M.probe_targets(
        [GS.C_DIR / "fixed_samples.c", GS.C_DIR / "advanced_fixed.c"]
    )
    assert len(payload["targets"]) == 2
    total = sum(row["findings_total"] for row in payload["targets"])
    assert payload["totals"]["findings_total"] == total
    for row in payload["targets"]:
        assert row["findings_total"] == sum(row["by_rule"].values())
        for rule in row["by_rule"]:
            assert rule.startswith("misra-c2012-")
    if payload["addon_available"]:
        assert total > 0
        assert payload["addon_error"] is None
        assert payload["targets"][0]["message_sample"]
    else:
        # 애드온이 없는 cppcheck(apt 버전 등)에서는 한계 로그를 남기고 0건으로 기록한다
        assert isinstance(payload["addon_error"], str) and payload["addon_error"]
        assert total == 0
