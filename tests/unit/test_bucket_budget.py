"""래칫 버킷별 예산 게이트 — 집계 · 정책 · 판정 · CLI 단위 테스트(정적 분석 QA #6).

보안 1건 증가 → FAIL · 타입 폴더/규칙 상한 → FAIL · 스타일 허용치 안 리팩토링 → PASS ·
감축 목표 초과 → WARN(비차단) 같은 시나리오를 스텁 집계로 고정하고, 실제 저장소
정책(bucket_policy.json)이 baseline.json 과 맞는지, 실도구에서 PASS 하는지도 본다.
"""

from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any

import pytest

from experiments.static_analysis import bucket_budget as B
from experiments.static_analysis import gate_static as G

ROOT = B.ROOT
POLICY_PATH = ROOT / "experiments" / "static_analysis" / "bucket_policy.json"
BASELINE_PATH = ROOT / "experiments" / "static_analysis" / "baseline.json"


def _finding(
    tool: str, rule: str, file: str, severity: str = "error"
) -> G.Finding:
    return G.Finding(
        tool=tool, rule=rule, severity=severity, file=file, line=1, message=rule
    )


def _findings() -> dict[str, list[G.Finding]]:
    """스텁 검출 — critical 3 · type_bug 2 · style 5 · 테스트 관용구 2(제외)."""
    return {
        "cppcheck": [],
        "ruff": [
            _finding("ruff", "S602", "experiments/a.py"),
            _finding("ruff", "S602", "tests/unit/test_a.py"),
            _finding("ruff", "F401", "experiments/c.py"),
            _finding("ruff", "E501", "experiments/d.py"),
            _finding("ruff", "E501", "experiments/d.py"),
            _finding("ruff", "E501", "experiments/d.py"),
            _finding("ruff", "E501", "tests/unit/test_e.py"),
            _finding("ruff", "E501", "tests/unit/test_e.py"),
            _finding("ruff", "S101", "tests/unit/test_a.py"),
        ],
        "mypy": [_finding("mypy", "index", "experiments/b.py")],
        "bandit": [
            _finding("bandit", "B311", "experiments/a.py", "low"),
            _finding("bandit", "B101", "tests/unit/test_a.py", "low"),
        ],
    }


def _current() -> dict[str, Any]:
    return B.aggregate_bucket_findings(_findings())


def _policy() -> dict[str, Any]:
    return {
        "schema_version": 1,
        "title": "스텁 정책",
        "baseline_commit": "abc1234",
        "buckets": {
            "critical_security": {
                "mode": "zero_growth", "baseline": 3, "cap": 3,
                "per_tool_cap": {"bandit": 1, "ruff": 2},
                "per_folder_cap": {"experiments": 2, "tests": 1},
            },
            "type_bug": {
                "mode": "capped", "baseline": 2, "cap": 2,
                "per_tool_cap": {"mypy": 1, "ruff": 1},
                "per_folder_cap": {"experiments": 2},
                "per_rule_cap": {"mypy:index": 1, "ruff:F401": 1},
            },
            "style": {
                "mode": "budget", "baseline": 5, "cap": 5, "target": 5,
                "per_tool_cap": {"ruff": 5},
                "per_folder_cap": {"experiments": 3, "tests": 2},
            },
        },
    }


def _env() -> dict[str, Any]:
    return {
        "python": "3.12.0",
        "platform": "test",
        "machine": "x86_64",
        "tools": {name: f"{name} 0.0" for name in G.TOOL_NAMES},
    }


# ── 1. 폴더 · 집계 ───────────────────────────────────────────────────────────
def test_folder_of_uses_top_level_directory() -> None:
    assert B.folder_of("experiments/a.py") == "experiments"
    assert B.folder_of("tests/unit/test_a.py") == "tests"
    assert B.folder_of("./experiments/physical_ai/x.py") == "experiments"
    assert B.folder_of("setup.py") == "(root)"


def test_aggregate_splits_buckets_and_excludes_test_idiom() -> None:
    current = _current()
    assert current["raw_total"] == 12
    assert current["gated_total"] == 10
    crit = current["buckets"]["critical_security"]
    assert crit["total"] == 3
    assert crit["by_tool"] == {"bandit": 1, "ruff": 2}
    assert crit["by_folder"] == {"experiments": 2, "tests": 1}
    assert crit["by_rule"] == {"bandit:B311": 1, "ruff:S602": 2}
    type_bug = current["buckets"]["type_bug"]
    assert type_bug["total"] == 2
    assert type_bug["by_rule"] == {"mypy:index": 1, "ruff:F401": 1}
    style = current["buckets"]["style"]
    assert style["total"] == 5
    assert style["by_folder"] == {"experiments": 3, "tests": 2}
    assert style["by_rule"] == {"ruff:E501": 5}


# ── 2. 버킷별 정책 판정 ──────────────────────────────────────────────────────
def test_evaluate_baseline_passes_all_buckets() -> None:
    result = B.evaluate_policy(_current(), _policy())
    assert result["ok"] is True
    assert result["verdict"] == "PASS"
    assert result["violations"] == []
    assert result["warnings"] == []
    for bucket in B.BUCKETS:
        assert result["buckets"][bucket]["status"] == "PASS"
    assert result["buckets"]["style"]["target_met"] is True
    assert result["buckets"]["critical_security"]["headroom"] == 0


def test_critical_security_one_increase_fails() -> None:
    findings = _findings()
    findings["bandit"].append(
        _finding("bandit", "B602", "experiments/z.py", "high")
    )
    result = B.evaluate_policy(B.aggregate_bucket_findings(findings), _policy())
    assert result["ok"] is False
    assert result["verdict"] == "FAIL"
    assert result["buckets"]["critical_security"]["status"] == "FAIL"
    kinds = {v["kind"] for v in result["buckets"]["critical_security"]["violations"]}
    assert "bucket_growth" in kinds
    assert result["buckets"]["type_bug"]["status"] == "PASS"
    assert result["buckets"]["style"]["status"] == "PASS"


def test_critical_security_shift_within_total_fails_by_tool_cap() -> None:
    findings = _findings()
    ruff = findings["ruff"]
    findings["ruff"] = [
        f for f in ruff
        if not (f.rule == "S602" and f.file == "tests/unit/test_a.py")
    ]
    findings["bandit"].append(_finding("bandit", "B602", "tests/unit/test_a.py"))
    current = B.aggregate_bucket_findings(findings)
    assert current["buckets"]["critical_security"]["total"] == 3
    result = B.evaluate_policy(current, _policy())
    assert result["ok"] is False
    crit = result["buckets"]["critical_security"]
    assert crit["total"] == 3 and crit["delta"] == 0
    assert crit["violations"] == [{
        "kind": "tool_over_cap", "bucket": "critical_security", "item": "bandit",
        "cap": 1, "current": 2, "delta": 1,
    }]


def test_type_bug_folder_over_cap_fails() -> None:
    policy = _policy()
    policy["buckets"]["type_bug"]["per_folder_cap"] = {"experiments": 1, "tests": 1}
    result = B.evaluate_policy(_current(), policy)
    assert result["ok"] is False
    type_bug = result["buckets"]["type_bug"]
    assert type_bug["total"] == 2
    assert [v["kind"] for v in type_bug["violations"]] == ["folder_over_cap"]
    assert type_bug["violations"][0]["item"] == "experiments"


def test_type_bug_new_rule_gets_zero_cap() -> None:
    findings = _findings()
    findings["mypy"] = [_finding("mypy", "operator", "experiments/b.py")]
    result = B.evaluate_policy(B.aggregate_bucket_findings(findings), _policy())
    assert result["ok"] is False
    violations = result["buckets"]["type_bug"]["violations"]
    assert [v["kind"] for v in violations] == ["rule_over_cap"]
    assert violations[0]["item"] == "mypy:operator"
    assert violations[0]["cap"] == 0 and violations[0]["current"] == 1


def test_new_folder_gets_zero_cap() -> None:
    findings = _findings()
    findings["ruff"].append(_finding("ruff", "F401", "newpkg/x.py"))
    result = B.evaluate_policy(B.aggregate_bucket_findings(findings), _policy())
    assert result["ok"] is False
    violations = result["buckets"]["type_bug"]["violations"]
    assert any(
        v["kind"] == "folder_over_cap" and v["item"] == "newpkg"
        for v in violations
    )


def test_style_above_target_warns_but_passes() -> None:
    policy = _policy()
    policy["buckets"]["style"]["target"] = 4
    result = B.evaluate_policy(_current(), policy)
    assert result["ok"] is True
    assert result["verdict"] == "PASS"
    style = result["buckets"]["style"]
    assert style["status"] == "WARN"
    assert style["target_met"] is False
    assert style["warnings"] == [{
        "kind": "above_target", "bucket": "style", "target": 4,
        "current": 5, "gap": 1, "headroom": 0,
    }]


def test_style_target_met_passes_without_warning() -> None:
    findings = _findings()
    kept: list[G.Finding] = []
    removed = False
    for finding in findings["ruff"]:
        if (
            not removed
            and finding.rule == "E501"
            and finding.file == "tests/unit/test_e.py"
        ):
            removed = True
            continue
        kept.append(finding)
    findings["ruff"] = kept
    policy = _policy()
    policy["buckets"]["style"]["target"] = 4
    result = B.evaluate_policy(B.aggregate_bucket_findings(findings), policy)
    style = result["buckets"]["style"]
    assert result["ok"] is True
    assert style["status"] == "PASS"
    assert style["total"] == 4 and style["headroom"] == 1
    assert style["target_met"] is True
    assert style["warnings"] == []


def test_style_over_cap_fails() -> None:
    findings = _findings()
    findings["ruff"].append(_finding("ruff", "E501", "experiments/d.py"))
    result = B.evaluate_policy(B.aggregate_bucket_findings(findings), _policy())
    assert result["ok"] is False
    style = result["buckets"]["style"]
    assert style["status"] == "FAIL"
    kinds = [v["kind"] for v in style["violations"]]
    assert "total_over_cap" in kinds
    assert "folder_over_cap" in kinds


def test_style_rule_reshuffle_within_budget_is_allowed() -> None:
    findings = _findings()
    kept: list[G.Finding] = []
    removed = False
    for finding in findings["ruff"]:
        if (
            not removed
            and finding.rule == "E501"
            and finding.file == "tests/unit/test_e.py"
        ):
            removed = True
            continue
        kept.append(finding)
    kept.append(_finding("ruff", "UP006", "tests/unit/test_e2.py"))
    findings["ruff"] = kept
    current = B.aggregate_bucket_findings(findings)
    assert current["buckets"]["style"]["total"] == 5
    assert current["buckets"]["style"]["by_rule"] == {"ruff:E501": 4, "ruff:UP006": 1}
    result = B.evaluate_policy(current, _policy())
    assert result["ok"] is True
    assert result["buckets"]["style"]["status"] == "PASS"


# ── 3. 정책 스키마 검증 ──────────────────────────────────────────────────────
def test_parse_policy_accepts_valid_and_rejects_bad_shapes() -> None:
    text = json.dumps(_policy())
    assert B.parse_policy_text(text)["schema_version"] == 1

    def bad(mutator: Any) -> None:
        policy = _policy()
        mutator(policy)
        with pytest.raises(ValueError):
            B.parse_policy_text(json.dumps(policy))

    with pytest.raises(ValueError):
        B.parse_policy_text("[]")
    bad(lambda p: p.update(schema_version=99))
    bad(lambda p: p["buckets"].pop("style"))
    bad(lambda p: p["buckets"]["style"].update(mode="loose"))
    bad(lambda p: p["buckets"]["type_bug"].update(baseline=-1))
    bad(lambda p: p["buckets"]["style"].pop("target"))
    bad(lambda p: p["buckets"]["style"].update(target=9))
    bad(lambda p: p["buckets"]["critical_security"]["per_tool_cap"].update(ruff="2"))
    bad(lambda p: p["buckets"]["type_bug"].update(per_folder_cap=[]))


# ── 4. 마크다운 ──────────────────────────────────────────────────────────────
def test_markdown_reports_warn_and_fail_details() -> None:
    policy = _policy()
    policy["buckets"]["style"]["target"] = 4
    result = B.evaluate_policy(_current(), policy)
    text = B.bucket_budget_markdown(result, policy, _env())
    assert "### 래칫 버킷별 예산 게이트 — PASS" in text
    assert "| style | budget | 5 | 5 | 5 | 4 | 0 | WARN |" in text
    assert "경고(비차단): style 5건 — 감축 목표 4까지 1건 남음" in text

    findings = _findings()
    findings["bandit"].append(_finding("bandit", "B602", "experiments/z.py"))
    failed = B.evaluate_policy(B.aggregate_bucket_findings(findings), _policy())
    text_fail = B.bucket_budget_markdown(failed, _policy(), _env())
    assert "### 래칫 버킷별 예산 게이트 — FAIL" in text_fail
    assert "**위반(FAIL)**" in text_fail
    assert "critical_security 3→4(+1)" in text_fail


# ── 5. CLI(스텁) ─────────────────────────────────────────────────────────────
def test_main_with_stubs_pass_fail_and_missing(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    policy_path = tmp_path / "bucket_policy.json"
    policy_path.write_text(json.dumps(_policy()), encoding="utf-8")
    out = tmp_path / "bucket-budget.json"
    md = tmp_path / "bucket-budget.md"
    monkeypatch.setattr(B.GS, "collect_environment", _env)
    monkeypatch.setattr(B, "run_bucket_counts", _current)

    assert B.main([
        "--policy", str(policy_path), "--json", str(out), "--md", str(md),
    ]) == 0
    payload = json.loads(out.read_text(encoding="utf-8"))
    assert payload["ok"] is True
    assert payload["verdict"] == "PASS"
    assert payload["buckets"]["critical_security"]["total"] == 3
    assert "PASS" in md.read_text(encoding="utf-8")

    findings = _findings()
    findings["bandit"].append(_finding("bandit", "B602", "experiments/z.py"))
    monkeypatch.setattr(
        B, "run_bucket_counts", lambda: B.aggregate_bucket_findings(findings)
    )
    assert B.main(["--policy", str(policy_path), "--json", str(out)]) == 1
    assert json.loads(out.read_text(encoding="utf-8"))["verdict"] == "FAIL"

    env = _env()
    env["tools"]["cppcheck"] = None
    monkeypatch.setattr(B.GS, "collect_environment", lambda: env)
    assert B.main(["--policy", str(policy_path)]) == 2
    monkeypatch.setattr(B.GS, "collect_environment", _env)
    assert B.main(["--policy", str(tmp_path / "nope.json")]) == 2


# ── 6. 실제 저장소 정책 계약 ─────────────────────────────────────────────────
def test_repo_policy_matches_baseline_contract() -> None:
    policy = B.parse_policy_text(POLICY_PATH.read_text(encoding="utf-8"))
    baseline = json.loads(BASELINE_PATH.read_text(encoding="utf-8"))
    buckets = baseline["totals"]["buckets"]
    for name in B.BUCKETS:
        spec = policy["buckets"][name]
        assert spec["baseline"] == buckets[name], name
        assert spec["cap"] == buckets[name], name
        assert sum(spec["per_tool_cap"].values()) == buckets[name], name
        assert sum(spec["per_folder_cap"].values()) == buckets[name], name
    style = policy["buckets"]["style"]
    assert style["mode"] == "budget"
    assert style["target"] == 5200 < style["cap"]
    type_bug = policy["buckets"]["type_bug"]
    assert type_bug["mode"] == "capped"
    assert sum(type_bug["per_rule_cap"].values()) == buckets["type_bug"]
    assert policy["buckets"]["critical_security"]["mode"] == "zero_growth"
    assert sum(buckets.values()) == policy["baseline_gated_total"] == 6402


_TOOLS_PRESENT = all(G.resolve_tool(name) is not None for name in G.TOOL_NAMES)


@pytest.mark.skipif(
    not _TOOLS_PRESENT, reason="cppcheck·ruff·mypy·bandit 이 PATH 에 없다"
)
def test_bucket_budget_runs_end_to_end_with_real_tools(tmp_path: Path) -> None:
    out = tmp_path / "bucket-budget.json"
    assert B.main(["--json", str(out)]) == 0
    payload = json.loads(out.read_text(encoding="utf-8"))
    assert payload["ok"] is True
    assert payload["verdict"] == "PASS"
    crit = payload["buckets"]["critical_security"]
    type_bug = payload["buckets"]["type_bug"]
    style = payload["buckets"]["style"]
    assert (crit["total"], crit["status"]) == (283, "PASS")
    assert (type_bug["total"], type_bug["status"]) == (759, "PASS")
    assert (style["total"], style["status"]) == (5360, "WARN")
    assert style["target_met"] is False
    assert payload["gated_total"] == 6402
    assert copy.deepcopy(payload["warnings"])[0]["kind"] == "above_target"
