"""E501 장문 라인 분포 분석기 단위 테스트 — 정적 분석 QA #9.

ruff JSON 파싱 · 토큰 기반 패턴 분류(주석·독스트링·f-string·문자열·호출·assert…) ·
폴더·난이도·길이 집계 · 우선순위 로드맵 정렬 · 마크다운 요약 · CLI 산출물 ·
실제 저장소 계약(4,867건 · 154파일 · 10폴더)을 본다.
"""

from __future__ import annotations

import json
import shutil
from pathlib import Path
from typing import Any

import pytest

from experiments.static_analysis import e501_profile as E


def _f(file: str, line: int = 1, width: int = 95) -> E.E501Finding:
    return E.E501Finding(file, line, width)


def _item(
    filename: str, row: int, width: int = 95, code: str = "E501"
) -> dict[str, Any]:
    return {
        "code": code,
        "filename": filename,
        "location": {"row": row, "column": 89},
        "message": f"Line too long ({width} > 88)",
    }


# ── 1. ruff JSON 파싱 ─────────────────────────────────────────────────────────
def test_parse_ruff_json_extracts_e501_with_width_and_relpath(tmp_path: Path) -> None:
    src = tmp_path / "pkg" / "m.py"
    src.parent.mkdir(parents=True)
    src.write_text("x = 1\n", encoding="utf-8")
    raw = json.dumps([
        _item(str(src), 7, 101),
        _item(str(src), 9, 90, code="E402"),
        {"code": "E501", "filename": str(src), "location": {}, "message": "x"},
        "not-a-dict",
    ])
    found = E.parse_ruff_json(raw, tmp_path)
    assert found == [E.E501Finding("pkg/m.py", 7, 101)]


def test_parse_ruff_json_tolerates_garbage() -> None:
    assert E.parse_ruff_json("not json", Path(".")) == []
    assert E.parse_ruff_json("{}", Path(".")) == []


# ── 2. 토큰 인덱스 ────────────────────────────────────────────────────────────
def test_token_index_marks_docstring_rows() -> None:
    source = '"""module doc\nsecond line\n"""\n\n\ndef f() -> None:\n    """fn doc"""\n'
    idx = E.token_index(source)
    assert {1, 2, 3, 7} <= idx.docstring_rows
    assert 6 not in idx.docstring_rows


def test_token_index_does_not_mark_assigned_string_as_docstring() -> None:
    source = 'X = """not a docstring\ncontinues\n"""\n'
    idx = E.token_index(source)
    assert idx.docstring_rows == set()
    assert {2, 3} <= idx.multiline_string_rows


def test_token_index_marks_fstring_rows() -> None:
    source = 'x = 1\ny = f"{x} and {x}"\n'
    idx = E.token_index(source)
    assert 2 in idx.fstring_rows


def test_token_index_collects_comment_columns() -> None:
    source = "x = 1  # trailing\n# full line\n"
    idx = E.token_index(source)
    assert idx.comment_cols == {1: 7, 2: 0}


def test_token_index_survives_broken_source() -> None:
    idx = E.token_index("def broken(:\n")
    assert idx.comment_cols == {}
    assert idx.docstring_rows == set()


# ── 3. 패턴 분류 ──────────────────────────────────────────────────────────────
def test_classify_comment_directive_and_docstring() -> None:
    code_line = "x = call(a, b)  # noqa: E402 - reason"
    ignore_line = "x = 1  # type: ignore"
    cols = {1: 0, 2: code_line.index("#"), 3: ignore_line.index("#")}
    idx = E.TokenIndex(cols, {4}, set(), set())
    assert E.classify("# a very long comment", 1, idx) == "comment"
    assert E.classify(code_line, 2, idx) == "directive"
    assert E.classify(ignore_line, 3, idx) == "directive"
    assert E.classify('"""doc line in docstring"""', 4, idx) == "docstring"


def test_classify_url_import_assert_signature() -> None:
    idx = E.TokenIndex({}, set(), set(), set())
    row = 'url = "https://example.com/a/very/long/path"'
    assert E.classify(row, 1, idx) == "url"
    assert E.classify("from pkg.mod import a, b, c", 1, idx) == "import"
    assert E.classify("assert value == 3, 'message'", 1, idx) == "assert"
    assert E.classify("def run(a: int, b: int) -> None:", 1, idx) == "signature"
    assert E.classify("@pytest.mark.parametrize('x', [1, 2])", 1, idx) == "signature"


def test_classify_fstring_and_multiline_string() -> None:
    idx = E.TokenIndex({}, set(), {1}, {2})
    assert E.classify('print(f"value {x} and {y}")', 1, idx) == "fstring"
    assert E.classify("    continued string text", 2, idx) == "string"


def test_classify_string_literal_vs_call_literal() -> None:
    idx = E.TokenIndex({}, set(), set(), set())
    assert E.classify('    "just a long string literal",', 1, idx) == "string"
    assert E.classify('    "key": {"a": 1, "b": 2},', 1, idx) == "call"
    assert E.classify("    result = helper(alpha, beta, gamma)", 1, idx) == "call"
    assert E.classify("    value += 1", 1, idx) == "other"


def test_kind_tier_mapping_covers_every_kind() -> None:
    assert set(E.KIND_TIER) == set(E.KIND_LABELS) == set(E.KIND_ORDER)
    assert {E.KIND_TIER[k] for k in E.KIND_TIER} == set(E.TIER_ORDER)
    assert E.KIND_TIER["call"] == "wrap"
    assert E.KIND_TIER["docstring"] == "text"
    assert E.KIND_TIER["url"] == "leave"


# ── 4. 폴더·스코프 헬퍼 ────────────────────────────────────────────────────────
def test_folder_of_and_scope_of() -> None:
    assert E.folder_of("experiments/wireless/day25/x.py") == "experiments/wireless"
    assert E.folder_of("sim/mujoco_sim.py") == "sim"
    assert E.folder_of("top.py") == "."
    assert E.scope_of("tests/unit/test_x.py") == "tests"
    assert E.scope_of("experiments/gate.py") == "source"


# ── 5. 집계·로드맵 ────────────────────────────────────────────────────────────
def _sample() -> tuple[list[E.E501Finding], dict[E.E501Finding, str]]:
    findings = [
        _f("experiments/wireless/a.py", 1, 95),
        _f("experiments/wireless/a.py", 2, 105),
        _f("experiments/wireless/b.py", 3, 120),
        _f("experiments/wireless/b.py", 4, 200),
        _f("tests/unit/test_x.py", 5, 90),
        _f("tests/unit/test_x.py", 6, 91),
        _f("experiments/wireless/a.py", 7, 89),
    ]
    kinds = {
        findings[0]: "call",
        findings[1]: "fstring",
        findings[2]: "docstring",
        findings[3]: "comment",
        findings[4]: "assert",
        findings[5]: "call",
        findings[6]: "url",
    }
    return findings, kinds


def test_build_report_aggregates_folder_tier_kind_and_scope() -> None:
    findings, kinds = _sample()
    report = E.build_report(
        findings, kinds=kinds, generated_on="t", top_files=2, wide_only=2
    )
    assert report["total"] == 7
    assert report["files"] == 3
    assert report["folders"] == 2
    assert report["by_scope"] == {"source": 5, "tests": 2}
    assert report["by_tier"] == {"wrap": 3, "text": 3, "leave": 1}
    rows = {row["kind"]: row for row in report["by_kind"]}
    assert rows["call"]["count"] == 2
    assert rows["call"]["tier"] == "wrap"
    assert sum(row["count"] for row in report["by_kind"]) == 7
    wireless = report["by_folder"][0]
    assert wireless["folder"] == "experiments/wireless"
    assert wireless["count"] == 5
    assert wireless["files"] == 2
    assert wireless["by_kind"] == {"call": 1, "docstring": 1, "fstring": 1,
                                   "comment": 1, "url": 1}
    assert wireless["by_tier"] == {"wrap": 1, "text": 3, "leave": 1}
    assert wireless["wrap_share"] == round(1 / 5, 4)
    assert len(report["top_files"]) == 2
    assert report["top_files"][0]["file"] == "experiments/wireless/a.py"
    assert report["top_files_total"] == 3


def test_build_report_length_and_wide_only() -> None:
    findings, kinds = _sample()
    report = E.build_report(findings, kinds=kinds, generated_on="t", wide_only=2)
    length = report["length"]
    assert length["min"] == 89
    assert length["max"] == 200
    assert length["median"] == 95
    assert length["buckets"] == {
        "89-100": 4, "101-110": 1, "111-120": 1, "121-150": 0, "151+": 1,
    }
    assert length["wide_only"] == 2
    assert length["wide_only_share"] == round(2 / 7, 4)


def test_roadmap_ranks_by_wrap_count_first() -> None:
    findings, kinds = _sample()
    report = E.build_report(findings, kinds=kinds, generated_on="t")
    first = report["roadmap"][0]
    assert first["rank"] == 1
    assert first["folder"] == "tests/unit"
    assert first["wrap"] == 2
    assert "줄바꿈 후보" in first["note"]
    second = report["roadmap"][1]
    assert second["folder"] == "experiments/wireless"
    assert second["wrap"] == 1


def test_build_report_handles_empty_input() -> None:
    report = E.build_report([], kinds={}, generated_on="t")
    assert report["total"] == 0
    assert report["by_tier"] == {"wrap": 0, "text": 0, "leave": 0}
    assert report["length"]["min"] == 0
    assert report["roadmap"] == []


# ── 6. 마크다운 요약 ─────────────────────────────────────────────────────────
def test_report_markdown_has_tables_and_notice() -> None:
    findings, kinds = _sample()
    report = E.build_report(findings, kinds=kinds, generated_on="t", wide_only=1)
    md = E.report_markdown(report)
    assert "E501 장문 라인 분포 분석" in md
    assert "정보성 · 비차단" in md
    assert "| 폴더 | 건수 | 파일 | 비중 | 줄바꿈 후보 |" in md
    assert "| 순위 | 폴더 | 건수 | 줄바꿈 후보 | 비중 | 메모 |" in md
    assert "experiments/wireless" in md
    assert "호출·리터럴" in md
    assert "비차단 정보성이며 코드를 고치지 않는다" in md


# ── 7. CLI ───────────────────────────────────────────────────────────────────
def test_cli_with_ruff_json_writes_outputs(tmp_path: Path, capsys: Any) -> None:
    src = tmp_path / "pkg" / "m.py"
    src.parent.mkdir(parents=True)
    src.write_text("x = call(alpha, beta, gamma, delta, epsilon, zeta, eta, theta)\n",
                   encoding="utf-8")
    ruff_json = tmp_path / "ruff.json"
    ruff_json.write_text(json.dumps([_item(str(src), 1, 95)]), encoding="utf-8")
    out = tmp_path / "out" / "e501.json"
    md = tmp_path / "out" / "e501.md"
    code = E.main([
        "--root", str(tmp_path), "--ruff-json", str(ruff_json),
        "--json", str(out), "--md", str(md),
    ])
    assert code == 0
    payload = json.loads(out.read_text(encoding="utf-8"))
    assert payload["total"] == 1
    assert payload["by_kind"][2]["kind"] == "call"
    assert payload["by_tier"]["wrap"] == 1
    assert "E501 장문 라인 분포 분석" in md.read_text(encoding="utf-8")
    assert "[e501-profile] 1건" in capsys.readouterr().out


def test_cli_write_failure_returns_2(tmp_path: Path) -> None:
    ruff_json = tmp_path / "ruff.json"
    ruff_json.write_text("[]", encoding="utf-8")
    blocker = tmp_path / "blocker"
    blocker.write_text("file, not dir", encoding="utf-8")
    code = E.main([
        "--root", str(tmp_path), "--ruff-json", str(ruff_json),
        "--json", str(blocker / "x.json"),
    ])
    assert code == 2


# ── 8. 실제 저장소 계약 ──────────────────────────────────────────────────────
def test_repo_e501_profile_contract() -> None:
    if shutil.which("ruff") is None:  # CI pytest 잡에는 ruff 없음
        pytest.skip("ruff not installed")
    findings, kinds, wide_only = E.collect(E.ROOT)
    report = E.build_report(
        findings, kinds=kinds, generated_on="t", wide_only=wide_only
    )
    assert report["total"] == 2167
    assert report["files"] == 144
    assert report["folders"] == 10
    assert report["by_tier"] == {"wrap": 533, "text": 1615, "leave": 19}
    assert report["length"]["wide_only"] == 1056
    # QA #16 — tests/unit 48파일 format: 659→179(9파일 0건), 1위 physical_ai 유지
    assert report["by_folder"][0]["folder"] == "experiments/physical_ai"
    assert report["by_folder"][0]["count"] == 680
    assert report["by_folder"][1]["folder"] == "experiments/wireless"
    assert report["by_folder"][1]["count"] == 500
    assert report["by_folder"][2]["folder"] == "experiments"
    assert report["by_folder"][2]["count"] == 479
    assert report["by_folder"][3]["folder"] == "tests/unit"
    assert report["by_folder"][3]["count"] == 179
    assert report["roadmap"][0]["folder"] == "experiments"
    assert report["roadmap"][1]["folder"] == "experiments/physical_ai"
    assert sum(row["count"] for row in report["by_folder"]) == 2167
    # 정적 분석 QA #10 — docker/e2e 30→6 · sim 70→21 · reports 81→43
    # 정적 분석 QA #11 — keywords 104→90 · e2e 110→44 · fault_injector 194→125
    # 정적 분석 QA #12 — physical_ai 1,741→1,271
    # QA #13 — physical_ai 1,271→680 (16파일 ruff format)
    # QA #14 — wireless 1,392→906 (전반부 30파일 format)
    # QA #15 — wireless 906→500 (후반부 22파일 format)
    # QA #16 — tests/unit 659→179 (48파일 format · 9파일 0건)
    by_folder = {row["folder"]: row["count"] for row in report["by_folder"]}
    assert by_folder["docker/e2e"] == 6
    assert by_folder["sim"] == 21
    assert by_folder["reports"] == 43
    assert by_folder["tests/keywords"] == 90
    assert by_folder["tests/e2e"] == 44
    assert by_folder["fault_injector"] == 125
    assert by_folder["experiments/physical_ai"] == 680
    assert by_folder["experiments/wireless"] == 500
