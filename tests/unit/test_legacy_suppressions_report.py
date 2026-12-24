"""범위 밖 레거시 억제 주석 분류 리포트 단위 테스트 — 정적 분석 QA #4.

디렉터리 버킷 · 사유 판별 · 규칙/웨이브 집계 · CLI(정보성 exit 0) ·
실제 저장소 계약(14건/10파일 — 웨이브 1 E402 14건·E731 12건, 웨이브 2 E402 불필요 억제
37건, 웨이브 3 E402 부트스트랩 인라인 53건 정리 후) ·
suppression_ledger --repo-audit 와의 수치 일치를 본다.
"""

from __future__ import annotations

import json
from pathlib import Path

from experiments.static_analysis import legacy_suppressions_report as R
from experiments.static_analysis import suppression_ledger as S

ROOT = R.ROOT


def _d(
    file: str, rule_id: str, text: str, *, tool: str = "ruff", line: int = 1
) -> S.SuppressionDirective:
    return S.SuppressionDirective(file, line, tool, rule_id, text)


def _write(root: Path, rel: str, text: str) -> None:
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


# ── 1. 분류 헬퍼 ─────────────────────────────────────────────────────────────
def test_directory_bucket_folds_to_first_two_segments() -> None:
    bucket = R.directory_bucket
    assert bucket("experiments/wireless/day25/x.py") == "experiments/wireless"
    assert bucket("tests/unit/test_keywords.py") == "tests/unit"
    assert bucket("experiments/gate.py") == "experiments"
    assert bucket("top.py") == "."


def test_has_reason_separates_codes_from_human_text() -> None:
    assert R.has_reason("# noqa: E402") is False
    assert R.has_reason("# noqa: E731") is False
    assert R.has_reason("# type: ignore  # noqa: E402") is False
    assert R.has_reason("# noqa: BLE001 - figures built with add_axes") is True
    assert R.has_reason("# noqa: E402  (sys.path 조정 후 임포트)") is True
    assert R.has_reason("# noqa: SLF001 - 검사 대상이 그 버퍼 자체다") is True


def test_unknown_rule_falls_back_to_last_wave() -> None:
    policy = R.policy_for("ZZ999")
    assert policy.wave == 3
    assert policy.category == "other"
    assert policy.risk == "unknown"
    assert R.policy_for("E402").wave == 1
    assert R.policy_for("BLE001").wave == 2


# ── 2. 집계 ──────────────────────────────────────────────────────────────────
def test_build_report_aggregates_rules_buckets_and_waves() -> None:
    directives = [
        _d("experiments/wireless/a.py", "E402", "# noqa: E402", line=1),
        _d("experiments/wireless/b.py", "E402", "# noqa: E402", line=2),
        _d("experiments/wireless/b.py", "E731", "# noqa: E731", line=3),
        _d("experiments/wireless/c.py", "BLE001", "# noqa: BLE001 - 사유", line=4),
        _d("experiments/gate.py", "SLF001", "# noqa: SLF001 - 사유", line=5),
        _d("tests/unit/test_x.py", "ZZ999", "# noqa: ZZ999", line=6),
    ]
    report = R.build_report(directives, generated_on="2026-12-24T09:00:00+09:00")
    assert report["total"] == 6
    assert report["files"] == 5
    assert report["by_tool"] == {"ruff": 6}
    assert report["reason_coverage"] == {"with_reason": 2, "without_reason": 4}
    # 건수 내림차순 · 같으면 규칙 ID 사전순
    assert list(report["by_rule"]) == ["E402", "BLE001", "E731", "SLF001", "ZZ999"]
    assert report["by_rule"]["E402"]["count"] == 2
    assert report["by_rule"]["E402"]["files"] == 2
    assert report["by_rule"]["E402"]["wave"] == 1
    assert report["by_rule"]["BLE001"]["with_reason"] == 1
    assert report["by_rule"]["ZZ999"]["wave"] == 3
    # 버킷: experiments/wireless 4 · experiments 1 · tests/unit 1
    assert report["by_bucket"][0] == {
        "bucket": "experiments/wireless",
        "count": 4,
        "share": round(4 / 6, 4),
        "rules": {"E402": 2, "BLE001": 1, "E731": 1},
    }
    # 웨이브 합 == 전체, 규칙은 겹치지 않게 한 번씩만
    waves = report["waves"]
    assert [w["wave"] for w in waves] == [1, 2, 3]
    assert sum(w["total"] for w in waves) == report["total"]
    assert [w["total"] for w in waves] == [3, 1, 2]
    assert [w["rules"] for w in waves] == [
        ["E402", "E731"], ["BLE001"], ["SLF001", "ZZ999"],
    ]
    assert waves[0]["buckets"][0] == {"bucket": "experiments/wireless", "count": 3}
    assert round(sum(w["share"] for w in waves), 3) == 1.0
    assert report["top_files"][0] == {
        "file": "experiments/wireless/b.py",
        "count": 2,
        "rules": {"E402": 1, "E731": 1},
    }


def test_build_report_respects_top_files_limit() -> None:
    directives = [
        _d(f"experiments/w/f{i}.py", "E402", "# noqa: E402", line=i)
        for i in range(5)
    ]
    report = R.build_report(directives, generated_on="t", top_files=2)
    assert len(report["top_files"]) == 2
    assert report["top_files_total"] == 5


def test_report_markdown_has_tables_and_notice() -> None:
    directives = [
        _d("experiments/wireless/a.py", "E402", "# noqa: E402"),
        _d("experiments/wireless/a.py", "E731", "# noqa: E731", line=2),
    ]
    report = R.build_report(directives, generated_on="t")
    md = R.report_markdown(report)
    assert "범위 밖 레거시 억제 주석 분류" in md
    assert "정보성 · 비차단" in md
    assert "| 규칙 | 건수 | 파일 |" in md
    assert "| 웨이브 | 내용 | 건수 |" in md
    assert "E402" in md and "E731" in md
    assert "experiments/wireless 2" in md
    assert "차단하지 않는다" in md


# ── 3. CLI ───────────────────────────────────────────────────────────────────
def test_cli_is_informational_and_writes_json_and_md(tmp_path: Path) -> None:
    _write(tmp_path, "legacy/a.py", "import os  # noqa: E402\n")
    _write(tmp_path, "legacy/b.py", "f = lambda x: x  # noqa: E731\n")
    out = tmp_path / "out" / "legacy.json"
    md = tmp_path / "out" / "legacy.md"
    code = R.main(["--root", str(tmp_path), "--json", str(out), "--md", str(md)])
    assert code == 0
    payload = json.loads(out.read_text(encoding="utf-8"))
    assert payload["informational"] is True
    assert payload["total"] == 2
    assert payload["by_rule"]["E402"]["count"] == 1
    assert payload["by_rule"]["E731"]["count"] == 1
    assert payload["waves"][0]["total"] == 2
    assert "범위 밖 레거시 억제 주석 분류" in md.read_text(encoding="utf-8")


# ── 4. 실제 저장소 계약 ──────────────────────────────────────────────────────
def test_repo_report_contract_matches_audit() -> None:
    directives = R.out_of_scope_directives(ROOT)
    report = R.build_report(directives, generated_on="2026-12-24T09:00:00+09:00")
    assert report["total"] == 14
    assert report["files"] == 10
    assert report["by_tool"] == {"ruff": 14}
    assert {rule: row["count"] for rule, row in report["by_rule"].items()} == {
        "E402": 8, "BLE001": 4, "B018": 1, "SLF001": 1,
    }
    assert report["reason_coverage"] == {"with_reason": 14, "without_reason": 0}
    # 사유 커버리지 100% — 규칙별로 사유 없는 억제가 0건이어야 한다(정적 분석 QA #10)
    assert all(row["without_reason"] == 0 for row in report["by_rule"].values())
    assert report["by_rule"]["B018"]["with_reason"] == 1
    assert [wave["total"] for wave in report["waves"]] == [8, 5, 1]
    assert sum(row["count"] for row in report["by_bucket"]) == 14
    assert report["by_bucket"][0] == {
        "bucket": "experiments/physical_ai",
        "count": 8,
        "share": round(8 / 14, 4),
        "rules": {"E402": 8},
    }
    assert report["by_bucket"][1] == {
        "bucket": "experiments/wireless",
        "count": 4,
        "share": round(4 / 14, 4),
        "rules": {"BLE001": 4},
    }
    assert report["by_bucket"][2] == {
        "bucket": "experiments",
        "count": 1,
        "share": round(1 / 14, 4),
        "rules": {"SLF001": 1},
    }
    assert report["by_bucket"][3] == {
        "bucket": "tests/unit",
        "count": 1,
        "share": round(1 / 14, 4),
        "rules": {"B018": 1},
    }
    assert report["waves"][0]["buckets"][0] == {
        "bucket": "experiments/physical_ai", "count": 8,
    }
    # suppression_ledger --repo-audit 의 정보성 수치와 같아야 한다
    audit = S.repo_audit(ROOT, ["experiments/static_analysis"])
    assert audit["out_of_scope_total"] == report["total"]
    assert audit["out_of_scope_files"] == report["files"]
    assert audit["out_of_scope_by_tool"] == report["by_tool"]
