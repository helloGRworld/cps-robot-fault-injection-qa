"""오탐 억제 관리 대장(suppression ledger) 단위 테스트 — 정적 분석 QA #3.

외부 도구 없이 스캐너(주석만 인식) · 대장 대조(미등록·만료·사유 누락·stale·TTL) ·
CLI 진입점을 검증한다. 실제 저장소 대장(suppressions.json)이 코드와 일치하는지도 본다.
"""

from __future__ import annotations

import datetime as dt
import json
from pathlib import Path
from typing import Any

from experiments.static_analysis import suppression_ledger as S

ROOT = S.ROOT
TODAY = dt.date(2026, 12, 24)


def _write(root: Path, rel: str, text: str) -> None:
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def _entry(**overrides: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "id": "SUP-001",
        "tool": "bandit",
        "rule_id": "B404",
        "file": "src/app.py",
        "reason": "셸 없이 인자 배열로 실행한다.",
        "owner": "static-analysis-qa",
        "created_on": "2026-12-01",
        "expires_on": "2027-06-30",
    }
    base.update(overrides)
    return base


def _ledger(
    entries: list[dict[str, Any]],
    scope: list[str] | None = None,
    ttl: int = 365,
) -> dict[str, Any]:
    return {
        "schema_version": 1,
        "scope": scope if scope is not None else ["src"],
        "policy": {"ttl_limit_days": ttl},
        "entries": entries,
    }


def _project(tmp_path: Path) -> None:
    _write(
        tmp_path, "src/app.py",
        "import subprocess  # nosec B404 - 사유: 도구 실행\n",
    )


# ── 1. 스캐너 ────────────────────────────────────────────────────────────────
def test_scan_python_only_counts_comments_not_strings() -> None:
    text = (
        'text = "# noqa: S101  # nosec B101"\n'
        '"""# noqa: F401"""\n'
        "import subprocess  # nosec B404 - 사유: 도구 실행\n"
        "call()  # noqa: S603  # nosec B603 - 사유: 셸 없이 실행\n"
        "x = 1  # noqa\n"
    )
    found = S.scan_python_text(text, "src/app.py")
    assert [(d.tool, d.rule_id) for d in found] == [
        ("bandit", "B404"),
        ("ruff", "S603"),
        ("bandit", "B603"),
        ("ruff", "ALL"),
    ]
    assert [d.line for d in found] == [3, 4, 4, 5]


def test_scan_c_only_counts_comments_not_strings() -> None:
    text = (
        "#include <stdio.h>\n"
        'const char *s = "cppcheck-suppress doubleFree";\n'
        'const char *t = "// cppcheck-suppress memleak";\n'
        "void f(void) {\n"
        "    // cppcheck-suppress unreadVariable\n"
        "    /* cppcheck-suppress pointerSize */\n"
        "    cppcheck_suppress_other();\n"
        "}\n"
    )
    found = S.scan_c_text(text, "src/drv.c")
    assert [(d.tool, d.rule_id, d.line) for d in found] == [
        ("cppcheck", "unreadVariable", 5),
        ("cppcheck", "pointerSize", 6),
    ]


def test_parse_codes_lists_and_defaults() -> None:
    assert S.parse_codes("S603") == ["S603"]
    assert S.parse_codes("B404, B603") == ["B404", "B603"]
    assert S.parse_codes(None) == ["ALL"]
    assert S.parse_codes("- 사유") == ["ALL"]


# ── 2. 대장 대조 ─────────────────────────────────────────────────────────────
def test_valid_ledger_passes(tmp_path: Path) -> None:
    _project(tmp_path)
    result = S.check_ledger(tmp_path, _ledger([_entry()]), TODAY)
    assert result["ok"] is True
    assert result["directives_total"] == 1
    assert result["matched_total"] == 1
    assert result["violations"] == []
    assert result["by_tool"] == {"bandit": 1}


def test_unregistered_suppression_fails(tmp_path: Path) -> None:
    _project(tmp_path)
    _write(
        tmp_path,
        "src/app.py",
        "import subprocess  # nosec B404 - 사유: 도구 실행\n"
        "eval(x)  # noqa: S307 - 사유: 실험용\n",
    )
    result = S.check_ledger(tmp_path, _ledger([_entry()]), TODAY)
    assert result["ok"] is False
    assert [v["kind"] for v in result["violations"]] == ["unregistered"]
    assert result["violations"][0]["rule_id"] == "S307"
    assert result["violations"][0]["line"] == 2


def test_expired_suppression_fails(tmp_path: Path) -> None:
    _project(tmp_path)
    entry = _entry(created_on="2026-01-01", expires_on="2026-12-23")
    result = S.check_ledger(tmp_path, _ledger([entry]), TODAY)
    assert result["ok"] is False
    assert [v["kind"] for v in result["violations"]] == ["expired"]
    assert "1일" in result["violations"][0]["detail"]


def test_missing_reason_fails(tmp_path: Path) -> None:
    _project(tmp_path)
    result = S.check_ledger(tmp_path, _ledger([_entry(reason="   ")]), TODAY)
    assert result["ok"] is False
    assert [v["kind"] for v in result["violations"]] == ["missing_reason"]


def test_missing_required_fields_fail(tmp_path: Path) -> None:
    _project(tmp_path)
    result = S.check_ledger(tmp_path, _ledger([_entry(owner="", expires_on="")]), TODAY)
    assert result["ok"] is False
    assert [v["kind"] for v in result["violations"]] == ["missing_field"]
    assert "owner" in result["violations"][0]["detail"]
    assert "expires_on" in result["violations"][0]["detail"]


def test_invalid_date_fails(tmp_path: Path) -> None:
    _project(tmp_path)
    result = S.check_ledger(tmp_path, _ledger([_entry(expires_on="2027/06/30")]), TODAY)
    assert result["ok"] is False
    assert [v["kind"] for v in result["violations"]] == ["invalid_date"]


def test_stale_entry_fails(tmp_path: Path) -> None:
    _project(tmp_path)
    entries = [_entry(), _entry(id="SUP-002", file="src/gone.py")]
    result = S.check_ledger(tmp_path, _ledger(entries), TODAY)
    assert result["ok"] is False
    assert [v["kind"] for v in result["violations"]] == ["stale"]
    assert result["violations"][0]["file"] == "src/gone.py"


def test_duplicate_entry_second_one_is_stale(tmp_path: Path) -> None:
    _project(tmp_path)
    entries = [_entry(), _entry(id="SUP-002")]
    result = S.check_ledger(tmp_path, _ledger(entries), TODAY)
    assert result["ok"] is False
    assert [v["kind"] for v in result["violations"]] == ["stale"]
    assert [(r["matched"], r["status"]) for r in result["entries"]] == [
        (True, "ok"),
        (False, "stale"),
    ]


def test_ttl_exceeded_fails(tmp_path: Path) -> None:
    _project(tmp_path)
    entry = _entry(created_on="2026-01-01", expires_on="2027-12-31")
    result = S.check_ledger(tmp_path, _ledger([entry], ttl=365), TODAY)
    assert result["ok"] is False
    assert [v["kind"] for v in result["violations"]] == ["ttl_exceeded"]


def test_scope_skips_generated_reports(tmp_path: Path) -> None:
    _project(tmp_path)
    _write(tmp_path, "reports/out.py", "x = 1  # noqa: E501\n")
    ledger = _ledger([_entry()], scope=["."])
    result = S.check_ledger(tmp_path, ledger, TODAY)
    assert result["ok"] is True
    assert result["directives_total"] == 1


# ── 3. CLI 진입점 ────────────────────────────────────────────────────────────
def test_cli_pass_and_fail_exit_codes(tmp_path: Path) -> None:
    _project(tmp_path)
    ledger_path = tmp_path / "suppressions.json"
    ledger_path.write_text(json.dumps(_ledger([_entry()])), encoding="utf-8")
    out = tmp_path / "ledger-result.json"
    md = tmp_path / "ledger.md"
    args = [
        "--root", str(tmp_path), "--ledger", str(ledger_path),
        "--json", str(out), "--md", str(md), "--today", "2026-12-24",
    ]
    assert S.main(args) == 0
    payload = json.loads(out.read_text(encoding="utf-8"))
    assert payload["ok"] is True
    assert "PASS" in md.read_text(encoding="utf-8")

    _write(tmp_path, "src/app.py", "eval(x)  # noqa: S307 - 사유: 실험\n")
    assert S.main(args) == 1
    assert json.loads(out.read_text(encoding="utf-8"))["ok"] is False

    missing = tmp_path / "nope.json"
    assert S.main(["--root", str(tmp_path), "--ledger", str(missing)]) == 2


def test_cli_repo_audit_is_informational(tmp_path: Path) -> None:
    _project(tmp_path)
    _write(tmp_path, "legacy/old.py", "x = 1  # noqa: E501\n")
    ledger_path = tmp_path / "suppressions.json"
    ledger_path.write_text(json.dumps(_ledger([_entry()])), encoding="utf-8")
    out = tmp_path / "ledger-result.json"
    args = [
        "--root", str(tmp_path), "--ledger", str(ledger_path),
        "--json", str(out), "--today", "2026-12-24", "--repo-audit",
    ]
    assert S.main(args) == 0
    audit = json.loads(out.read_text(encoding="utf-8"))["repo_audit"]
    assert audit["managed_total"] == 1
    assert audit["out_of_scope_total"] == 1
    assert audit["out_of_scope_files"] == 1
    assert audit["out_of_scope_by_tool"] == {"ruff": 1}


# ── 4. 실제 저장소 대장 계약 ─────────────────────────────────────────────────
def test_repo_ledger_covers_all_managed_suppressions() -> None:
    ledger_path = ROOT / "experiments" / "static_analysis" / "suppressions.json"
    ledger = json.loads(ledger_path.read_text(encoding="utf-8"))
    assert ledger["scope"] == ["experiments/static_analysis"]
    result = S.check_ledger(ROOT, ledger, TODAY)
    assert result["ok"] is True
    assert result["violation_counts"] == {}
    assert result["directives_total"] == result["entries_total"] == 25
    assert result["matched_total"] == 25
    assert result["by_tool"] == {"bandit": 10, "cppcheck": 1, "ruff": 14}
