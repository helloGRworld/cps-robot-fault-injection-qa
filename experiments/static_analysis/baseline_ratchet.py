#!/usr/bin/env python3
"""정적 분석 baseline/ratchet 게이트 — 레거시 부채가 늘지 않을 때만 통과한다.

gate_static.py 의 repo 스캐너(cppcheck·ruff·mypy·bandit)를 재사용해 현재 검출을
모으고, baseline.json 에 고정한 기준선과 규칙별로 비교한다.

  · scope 분리 : tests/ 아래는 test, 나머지(프로덕션·실험)는 source.
  · 테스트 관용구 분리 : test scope 의 ruff S101 · bandit B101(assert)은 오탐으로 보고
    test_idiom 으로 따로 센다. source 의 assert 는 그대로 게이트 대상이다.
  · 우선순위 버킷 : critical_security > type_bug > style.
  · 래칫 비교 : 규칙별(scope:rule) 또는 도구별 합계가 기준선보다 늘면 FAIL(종료 코드 1),
    같으면 PASS, 줄면 PASS 와 함께 기준선 하향 갱신을 권고한다.

    python3 experiments/static_analysis/baseline_ratchet.py
    python3 experiments/static_analysis/baseline_ratchet.py --update-baseline
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import sys
import time
from collections import Counter
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

# 사유: 프로젝트 루트를 sys.path에 추가한 뒤 import한다.
from experiments.static_analysis import gate_static as GS  # noqa: E402

SCHEMA_VERSION = 1
DEFAULT_BASELINE = HERE / "baseline.json"
DEFAULT_JSON = ROOT / "reports" / "static-analysis" / "ratchet.json"
TOOL_NAMES: tuple[str, ...] = GS.TOOL_NAMES

BUCKET_CRITICAL = "critical_security"
BUCKET_TYPE = "type_bug"
BUCKET_STYLE = "style"
BUCKETS: tuple[str, ...] = (BUCKET_CRITICAL, BUCKET_TYPE, BUCKET_STYLE)

# test scope 에서 오탐으로 분리하는 규칙 (assert 관용구)
TEST_IDIOM_RULES: dict[str, frozenset[str]] = {
    "ruff": frozenset({"S101"}),
    "bandit": frozenset({"B101"}),
}

# cppcheck 규칙 중 메모리·경계·NULL 처럼 치명/보안 버킷으로 보는 것
CPPCHECK_CRITICAL_RULES: frozenset[str] = frozenset({
    "nullPointer", "arrayIndexOutOfBounds", "bufferAccessOutOfBounds",
    "uninitvar", "uninitdata", "uninitStructMember", "memleak",
    "zerodivcond", "shiftNegative", "shiftTooManyBits",
    "shiftTooManyBitsSigned", "negativeIndex", "derefInvalidIterator",
    "invalidPointer", "outOfBounds", "returnAddressOfFunctionParameter",
})

CPPCHECK_TYPE_BUG_SEVERITIES: frozenset[str] = frozenset({
    "error", "warning", "performance", "portability",
})

# #2 에서 cppcheck 정보성 1건이 실제로 어떻게 정리됐는지 기준선에 남기는 기록.
CLEANUP_RECORD: dict[str, Any] = {
    "cppcheck_useStlAlgorithm": {
        "rule": "useStlAlgorithm",
        "file": "cpp/safety_monitor/src/safety_monitor.cpp",
        "before_line": 40,
        "before": 1,
        "after": 0,
        "how": "raw loop(all_finite)를 std::all_of 로 정리 (<algorithm>)",
    },
}

ToolCounts = dict[str, Any]
CountsByTool = dict[str, ToolCounts]


def normalize_path(path: str, root: Path = ROOT) -> str:
    """ruff 는 절대 경로, bandit·mypy·cppcheck 는 상대 경로 — 하나로 맞춘다."""
    p = Path(path)
    if p.is_absolute():
        try:
            return p.resolve().relative_to(root.resolve()).as_posix()
        except ValueError:
            return p.as_posix()
    text = p.as_posix()
    while text.startswith("./"):
        text = text[2:]
    return text


def scope_of(path: str) -> str:
    """tests 세그먼트가 있으면 test, 아니면 source."""
    return "test" if "tests" in Path(path).parts else "source"


def bucket_of(tool: str, rule: str, severity: str) -> str:
    """규칙을 우선순위 버킷(critical_security · type_bug · style)으로 분류한다."""
    if tool == "bandit":
        return BUCKET_CRITICAL
    if tool == "mypy":
        return BUCKET_TYPE
    if tool == "ruff":
        if rule.startswith("S"):
            return BUCKET_CRITICAL
        if rule.startswith(("F", "B", "E9", "W6")):
            return BUCKET_TYPE
        return BUCKET_STYLE
    if tool == "cppcheck":
        if rule in CPPCHECK_CRITICAL_RULES:
            return BUCKET_CRITICAL
        if severity in CPPCHECK_TYPE_BUG_SEVERITIES:
            return BUCKET_TYPE
        return BUCKET_STYLE
    return BUCKET_STYLE


def is_test_idiom(tool: str, scope: str, rule: str) -> bool:
    """test scope 의 assert(S101·B101)는 결함이 아닌 테스트 관용구로 본다."""
    return scope == "test" and rule in TEST_IDIOM_RULES.get(tool, frozenset())


def aggregate_tool(tool: str, findings: Sequence[GS.Finding]) -> ToolCounts:
    """한 도구의 검출을 scope · 테스트 관용구 · 버킷 · 규칙별로 집계한다."""
    by_rule: Counter[str] = Counter()
    source_by_id: Counter[str] = Counter()
    test_by_id: Counter[str] = Counter()
    idiom_by_id: Counter[str] = Counter()
    buckets: Counter[str] = Counter()
    source_total = 0
    test_all_total = 0
    for f in findings:
        path = normalize_path(f.file)
        scope = scope_of(path)
        if scope == "test":
            test_all_total += 1
        if is_test_idiom(tool, scope, f.rule):
            idiom_by_id[f.rule] += 1
            continue
        by_rule[f"{scope}:{f.rule}"] += 1
        buckets[bucket_of(tool, f.rule, f.severity)] += 1
        if scope == "test":
            test_by_id[f.rule] += 1
        else:
            source_total += 1
            source_by_id[f.rule] += 1
    idiom_total = sum(idiom_by_id.values())
    test_gated_total = sum(test_by_id.values())
    return {
        "raw_total": len(findings),
        "source_total": source_total,
        "test_all_total": test_all_total,
        "test_idiom_total": idiom_total,
        "excluded_total": idiom_total,
        "test_total": test_gated_total,
        "gated_total": source_total + test_gated_total,
        "by_rule": dict(sorted(by_rule.items())),
        "source_by_id": dict(sorted(source_by_id.items())),
        "test_by_id": dict(sorted(test_by_id.items())),
        "test_idiom_by_id": dict(sorted(idiom_by_id.items())),
        "buckets": {b: int(buckets.get(b, 0)) for b in BUCKETS},
    }


def summarize(counts_by_tool: CountsByTool) -> dict[str, Any]:
    """도구별 집계를 전체 합계와 버킷 합계로 접는다."""
    buckets: Counter[str] = Counter()
    out: dict[str, Any] = {
        "raw_total": 0,
        "source_total": 0,
        "test_total": 0,
        "test_idiom_total": 0,
        "gated_total": 0,
    }
    for tool in TOOL_NAMES:
        row = counts_by_tool.get(tool, {})
        for key in ("raw_total", "source_total", "test_total", "test_idiom_total",
                    "gated_total"):
            out[key] += int(row.get(key, 0))
        buckets.update(row.get("buckets", {}))
    out["buckets"] = {b: int(buckets.get(b, 0)) for b in BUCKETS}
    return out


def build_baseline(
    counts_by_tool: CountsByTool,
    environment: dict[str, Any],
    generated_at: str | None = None,
) -> dict[str, Any]:
    """기준선 payload — 분리 전 raw 와 분리 후 gated 를 나란히 남긴다."""
    return {
        "schema_version": SCHEMA_VERSION,
        "generated_at": generated_at or dt.datetime.now(dt.UTC).isoformat(
            timespec="seconds"
        ),
        "environment": environment,
        "policy": {
            "test_path_rule": "path segment 'tests' -> test, else source",
            "test_idiom_rules": {t: sorted(r) for t, r in TEST_IDIOM_RULES.items()},
            "buckets": list(BUCKETS),
            "missing_tool_behavior": "error (exit 2)",
        },
        "tools": counts_by_tool,
        "totals": summarize(counts_by_tool),
        "cleanup": CLEANUP_RECORD,
    }


def serialize_baseline(payload: dict[str, Any]) -> str:
    """기준선 JSON 문자열(정렬 키 · UTF-8 · 끝 개행)."""
    return json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n"


def parse_baseline_text(text: str) -> dict[str, Any]:
    """기준선 JSON 문자열을 읽고 스키마를 검증한다."""
    data = json.loads(text)
    if not isinstance(data, dict):
        raise ValueError("baseline must be a JSON object")
    if data.get("schema_version") != SCHEMA_VERSION:
        raise ValueError(f"unsupported schema_version: {data.get('schema_version')!r}")
    tools = data.get("tools")
    if not isinstance(tools, dict):
        raise ValueError("baseline has no tools object")
    for tool in TOOL_NAMES:
        if tool not in tools or not isinstance(tools[tool], dict):
            raise ValueError(f"baseline is missing tool: {tool}")
    return data


def compare_counts(
    current_tools: CountsByTool, baseline_tools: CountsByTool
) -> dict[str, Any]:
    """규칙별(scope:rule)과 도구별 합계를 기준선과 비교해 래칫 판정을 돌려준다."""
    regressions: list[dict[str, Any]] = []
    improvements: list[dict[str, Any]] = []
    total_regressions: list[dict[str, Any]] = []
    total_improvements: list[dict[str, Any]] = []
    for tool in TOOL_NAMES:
        cur = current_tools.get(tool, {})
        base = baseline_tools.get(tool, {})
        cur_rules = cur.get("by_rule", {}) or {}
        base_rules = base.get("by_rule", {}) or {}
        for key in sorted(set(cur_rules) | set(base_rules)):
            c = int(cur_rules.get(key, 0))
            b = int(base_rules.get(key, 0))
            if c == b:
                continue
            scope, _, rule = key.partition(":")
            entry = {
                "tool": tool, "scope": scope, "rule": rule,
                "baseline": b, "current": c, "delta": c - b,
            }
            if c > b:
                regressions.append(entry)
            else:
                improvements.append(entry)
        ct = int(cur.get("gated_total", 0))
        bt = int(base.get("gated_total", 0))
        if ct != bt:
            entry_t = {"tool": tool, "baseline": bt, "current": ct, "delta": ct - bt}
            if ct > bt:
                total_regressions.append(entry_t)
            else:
                total_improvements.append(entry_t)
    ok = not regressions and not total_regressions
    return {
        "ok": ok,
        "verdict": "PASS" if ok else "FAIL",
        "regressions": regressions,
        "improvements": improvements,
        "total_regressions": total_regressions,
        "total_improvements": total_improvements,
        "recommend_update": ok and bool(improvements or total_improvements),
    }


def run_counts() -> CountsByTool:
    """gate_static.py 의 repo 스캐너를 그대로 돌려 도구별 집계를 만든다."""
    scanners: dict[str, Callable[[], list[GS.Finding]]] = {
        "cppcheck": GS.scan_cpp_repo,
        "ruff": GS.scan_ruff_repo,
        "mypy": GS.scan_mypy_repo,
        "bandit": GS.scan_bandit_repo,
    }
    out: CountsByTool = {}
    for tool in TOOL_NAMES:
        try:
            findings = scanners[tool]()
        except Exception as exc:  # noqa: BLE001 - 도구 실패는 게이트를 세워야 한다
            msg = f"{tool} scan failed: {type(exc).__name__}: {exc}"
            raise RuntimeError(msg) from exc
        out[tool] = aggregate_tool(tool, findings)
    return out


def ratchet_markdown(
    result: dict[str, Any], counts_by_tool: CountsByTool, baseline_tools: CountsByTool
) -> str:
    """CI Step Summary·기록용 마크다운 요약."""
    lines = [
        "### 레거시 기준선 래칫 게이트 — " + str(result["verdict"]),
        "",
        "| 도구 | raw | assert(제외) | 게이트 | source | test | 기준선 |",
        "|---|---|---|---|---|---|---|",
    ]
    for tool in TOOL_NAMES:
        row = counts_by_tool.get(tool, {})
        base = baseline_tools.get(tool, {})
        lines.append(
            f"| {tool} | {row.get('raw_total', 0)} | {row.get('test_idiom_total', 0)} "
            f"| {row.get('gated_total', 0)} | {row.get('source_total', 0)} "
            f"| {row.get('test_total', 0)} | {base.get('gated_total', 0)} |"
        )
    lines.append("")
    reg = result.get("regressions", [])
    imp = result.get("improvements", [])
    if reg:
        lines.append("- **증가(FAIL)**: " + ", ".join(
            f"{e['tool']} {e['scope']}:{e['rule']} {e['baseline']}→{e['current']}"
            for e in reg
        ))
    if imp:
        lines.append("- 감소(기준선 하향 권고): " + ", ".join(
            f"{e['tool']} {e['scope']}:{e['rule']} {e['baseline']}→{e['current']}"
            for e in imp
        ))
    if result.get("recommend_update"):
        lines.append("- 권고: `python3 experiments/static_analysis/baseline_ratchet.py "
                     "--update-baseline` 로 기준선을 내릴 것.")
    if not reg and not imp:
        lines.append("- 기준선과 동일 — 변화 없음.")
    return "\n".join(lines) + "\n"


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(description="정적 분석 baseline/ratchet 게이트")
    ap.add_argument("--baseline", default=str(DEFAULT_BASELINE),
                    help="기준선 JSON 경로")
    ap.add_argument("--update-baseline", action="store_true",
                    help="현재 검출로 baseline.json 을 새로 쓴다")
    ap.add_argument("--json", dest="json_path", default=str(DEFAULT_JSON),
                    help="래칫 판정 JSON 출력 경로")
    ap.add_argument("--md", dest="md_path", default="", help="마크다운 요약 경로(선택)")
    return ap


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    started = time.monotonic()
    environment = GS.collect_environment()
    missing = [t for t in TOOL_NAMES if environment["tools"].get(t) is None]
    if missing:
        print(f"[ratchet] 도구 없음: {', '.join(missing)}", file=sys.stderr)
        return 2

    counts = run_counts()
    baseline_path = Path(args.baseline)
    if not baseline_path.is_absolute():
        baseline_path = ROOT / baseline_path

    if args.update_baseline:
        payload = build_baseline(counts, environment)
        baseline_path.parent.mkdir(parents=True, exist_ok=True)
        baseline_path.write_text(serialize_baseline(payload), encoding="utf-8")
        print(f"[ratchet] baseline 갱신 → {baseline_path}")
        print(ratchet_markdown(
            {"verdict": "BASELINE", "regressions": [], "improvements": [],
             "recommend_update": False},
            counts, counts,
        ))
        return 0

    if not baseline_path.exists():
        print(f"[ratchet] 기준선 없음: {baseline_path}", file=sys.stderr)
        return 2
    baseline = parse_baseline_text(baseline_path.read_text(encoding="utf-8"))
    result = compare_counts(counts, baseline["tools"])
    md = ratchet_markdown(result, counts, baseline["tools"])

    json_path = Path(args.json_path)
    if not json_path.is_absolute():
        json_path = ROOT / json_path
    json_path.parent.mkdir(parents=True, exist_ok=True)
    payload_out: dict[str, Any] = {
        "generated_at": dt.datetime.now(dt.UTC).isoformat(timespec="seconds"),
        "environment": environment,
        "baseline": str(baseline_path),
        "seconds": round(time.monotonic() - started, 2),
        "current_tools": counts,
        "baseline_tools": baseline["tools"],
        **result,
    }
    json_path.write_text(
        json.dumps(payload_out, ensure_ascii=False, indent=2, sort_keys=True),
        encoding="utf-8",
    )
    if args.md_path:
        md_path = Path(args.md_path)
        if not md_path.is_absolute():
            md_path = ROOT / md_path
        md_path.parent.mkdir(parents=True, exist_ok=True)
        md_path.write_text(md, encoding="utf-8")
    print(md)
    print(f"[ratchet] {result['verdict']} → {json_path} "
          f"({payload_out['seconds']} s)")
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
