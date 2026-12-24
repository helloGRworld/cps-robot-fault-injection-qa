#!/usr/bin/env python3
"""래칫 버킷별 예산 게이트 — 버킷마다 다른 규칙으로 기준선을 지킨다(정적 분석 QA #6).

baseline_ratchet.py 는 모든 규칙을 같은 잣대(늘면 FAIL)로 본다. 이 게이트는 같은
검출을 우선순위 버킷(critical_security · type_bug · style)으로 나눈 뒤, 버킷마다
다른 정책을 bucket_policy.json 에 명문화해 적용한다.

  · critical_security — zero_growth : 증가 0건 허용. 도구·폴더별 상한도 기준선과 같다.
  · type_bug          — capped      : 총량 상한 + 도구·폴더·규칙별 상한.
  · style             — budget      : 허용치(cap) 이하이면 PASS, 감축 목표(target)를
                                      넘으면 WARN(비차단). 규칙별 상한은 두지 않아
                                      총량 예산 안에서 규칙 간 이동을 허용한다.

상한 목록(per_tool_cap · per_folder_cap · per_rule_cap)에 없는 항목이 1건이라도
생기면 상한 0으로 보고 FAIL 한다 — 새 규칙·새 폴더가 상한을 우회하지 못한다.

    python3 experiments/static_analysis/bucket_budget.py \\
        --policy experiments/static_analysis/bucket_policy.json \\
        --json reports/static-analysis/bucket-budget.json \\
        --md reports/static-analysis/bucket-budget.md
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import sys
import time
from collections import Counter
from collections.abc import Sequence
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

# 사유: 단독 실행 때 루트를 sys.path에 넣은 뒤 게이트 도구를 불러온다.
from experiments.static_analysis import baseline_ratchet as BR  # noqa: E402
from experiments.static_analysis import gate_static as GS  # noqa: E402

SCHEMA_VERSION = 1
DEFAULT_POLICY = HERE / "bucket_policy.json"
DEFAULT_JSON = ROOT / "reports" / "static-analysis" / "bucket-budget.json"
TOOL_NAMES: tuple[str, ...] = GS.TOOL_NAMES
BUCKETS: tuple[str, ...] = BR.BUCKETS
MODES: tuple[str, ...] = ("zero_growth", "capped", "budget")
# (정책 키, 위반 종류 접두, 현재 집계 필드)
CAP_FIELDS: tuple[tuple[str, str, str], ...] = (
    ("per_tool_cap", "tool", "by_tool"),
    ("per_folder_cap", "folder", "by_folder"),
    ("per_rule_cap", "rule", "by_rule"),
)


def folder_of(path: str) -> str:
    """정규화 경로의 첫 폴더(최상위 디렉터리)를 돌려준다."""
    text = BR.normalize_path(path)
    if "/" not in text:
        return "(root)"
    return text.split("/", 1)[0]


def aggregate_bucket_findings(
    findings_by_tool: dict[str, Sequence[GS.Finding]],
) -> dict[str, Any]:
    """도구별 검출을 버킷별 총량 · 도구 · 폴더 · 규칙 집계로 접는다.

    baseline_ratchet 과 같은 경계를 쓴다 — test scope 의 assert(S101·B101)는
    테스트 관용구로 제외하고, 나머지를 bucket_of 로 세 버킷에 나눈다.
    """
    totals: dict[str, Counter[str]] = {
        bucket: Counter() for bucket in BUCKETS
    }
    by_tool: dict[str, Counter[str]] = {bucket: Counter() for bucket in BUCKETS}
    by_folder: dict[str, Counter[str]] = {bucket: Counter() for bucket in BUCKETS}
    by_rule: dict[str, Counter[str]] = {bucket: Counter() for bucket in BUCKETS}
    raw_total = 0
    gated_total = 0
    for tool in TOOL_NAMES:
        findings = findings_by_tool.get(tool, ())
        raw_total += len(findings)
        for finding in findings:
            path = BR.normalize_path(finding.file)
            scope = BR.scope_of(path)
            if BR.is_test_idiom(tool, scope, finding.rule):
                continue
            bucket = BR.bucket_of(tool, finding.rule, finding.severity)
            totals[bucket]["total"] += 1
            by_tool[bucket][tool] += 1
            by_folder[bucket][folder_of(path)] += 1
            by_rule[bucket][f"{tool}:{finding.rule}"] += 1
            gated_total += 1
    buckets: dict[str, Any] = {}
    for bucket in BUCKETS:
        buckets[bucket] = {
            "total": int(totals[bucket]["total"]),
            "by_tool": dict(sorted(by_tool[bucket].items())),
            "by_folder": dict(sorted(by_folder[bucket].items())),
            "by_rule": dict(sorted(by_rule[bucket].items())),
        }
    return {
        "raw_total": raw_total,
        "gated_total": gated_total,
        "buckets": buckets,
    }


def parse_policy_text(text: str) -> dict[str, Any]:
    """정책 JSON 문자열을 읽고 스키마를 검증한다."""
    data = json.loads(text)
    if not isinstance(data, dict):
        raise ValueError("policy must be a JSON object")
    if data.get("schema_version") != SCHEMA_VERSION:
        raise ValueError(
            f"unsupported schema_version: {data.get('schema_version')!r}"
        )
    buckets = data.get("buckets")
    if not isinstance(buckets, dict):
        raise ValueError("policy has no buckets object")
    for bucket in BUCKETS:
        spec = buckets.get(bucket)
        if not isinstance(spec, dict):
            raise ValueError(f"policy is missing bucket: {bucket}")
        mode = spec.get("mode")
        if mode not in MODES:
            raise ValueError(f"unknown mode for {bucket}: {mode!r}")
        for key in ("baseline", "cap"):
            value = spec.get(key)
            if not isinstance(value, int) or isinstance(value, bool) or value < 0:
                raise ValueError(f"{bucket}.{key} must be a non-negative int")
        if mode == "budget":
            target = spec.get("target")
            if not isinstance(target, int) or isinstance(target, bool):
                raise ValueError(f"{bucket}.target must be an int for budget mode")
            if target < 0 or target > spec["cap"]:
                raise ValueError(f"{bucket}.target must be within 0..cap")
        for key, _, _ in CAP_FIELDS:
            caps = spec.get(key)
            if caps is None:
                continue
            if not isinstance(caps, dict):
                raise ValueError(f"{bucket}.{key} must be an object")
            for item, limit in caps.items():
                if not isinstance(limit, int) or isinstance(limit, bool) or limit < 0:
                    raise ValueError(f"{bucket}.{key}.{item} must be a non-negative int")
    return data


def evaluate_bucket(
    bucket: str, spec: dict[str, Any], current_bucket: dict[str, Any]
) -> dict[str, Any]:
    """버킷 하나를 정책과 대조해 상태(PASS/WARN/FAIL)와 위반·경고를 돌려준다."""
    mode = str(spec["mode"])
    baseline = int(spec["baseline"])
    cap = int(spec["cap"])
    target = int(spec["target"]) if mode == "budget" else None
    total = int(current_bucket.get("total", 0))
    violations: list[dict[str, Any]] = []
    warnings: list[dict[str, Any]] = []

    if mode == "zero_growth":
        if total > baseline:
            violations.append({
                "kind": "bucket_growth", "bucket": bucket,
                "baseline": baseline, "current": total, "delta": total - baseline,
            })
    elif mode == "capped":
        if total > cap:
            violations.append({
                "kind": "total_over_cap", "bucket": bucket,
                "cap": cap, "current": total, "delta": total - cap,
            })
    else:  # budget
        if total > cap:
            violations.append({
                "kind": "total_over_cap", "bucket": bucket,
                "cap": cap, "current": total, "delta": total - cap,
            })
        elif target is not None and total > target:
            warnings.append({
                "kind": "above_target", "bucket": bucket,
                "target": target, "current": total, "gap": total - target,
                "headroom": cap - total,
            })

    for policy_key, kind, field in CAP_FIELDS:
        caps = spec.get(policy_key)
        if caps is None:
            continue
        current_items = current_bucket.get(field, {}) or {}
        for item in sorted(set(caps) | set(current_items)):
            limit = int(caps.get(item, 0))
            value = int(current_items.get(item, 0))
            if value > limit:
                violations.append({
                    "kind": f"{kind}_over_cap", "bucket": bucket, "item": item,
                    "cap": limit, "current": value, "delta": value - limit,
                })

    status = "FAIL" if violations else ("WARN" if warnings else "PASS")
    target_met: bool | None = None
    if mode == "budget" and target is not None:
        target_met = total <= target and not violations
    return {
        "bucket": bucket,
        "mode": mode,
        "baseline": baseline,
        "cap": cap,
        "target": target,
        "total": total,
        "delta": total - baseline,
        "headroom": cap - total,
        "target_met": target_met,
        "status": status,
        "ok": not violations,
        "violations": violations,
        "warnings": warnings,
    }


def evaluate_policy(
    current: dict[str, Any], policy: dict[str, Any]
) -> dict[str, Any]:
    """버킷별 정책 평가를 모아 전체 판정을 돌려준다."""
    results: dict[str, Any] = {}
    violations: list[dict[str, Any]] = []
    warnings: list[dict[str, Any]] = []
    for bucket in BUCKETS:
        spec = policy["buckets"][bucket]
        current_bucket = (current.get("buckets") or {}).get(bucket, {})
        result = evaluate_bucket(bucket, spec, current_bucket)
        results[bucket] = result
        violations.extend(result["violations"])
        warnings.extend(result["warnings"])
    ok = not violations
    return {
        "ok": ok,
        "verdict": "PASS" if ok else "FAIL",
        "buckets": results,
        "violations": violations,
        "warnings": warnings,
        "gated_total": int(current.get("gated_total", 0)),
        "raw_total": int(current.get("raw_total", 0)),
    }


def bucket_budget_markdown(
    result: dict[str, Any], policy: dict[str, Any], environment: dict[str, Any]
) -> str:
    """CI Step Summary · 기록용 마크다운 요약."""
    lines = [
        f"### 래칫 버킷별 예산 게이트 — {result['verdict']}", "",
        "| 버킷 | 모드 | 기준선 | 현재 | 상한 | 목표 | 여유 | 상태 |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for bucket in BUCKETS:
        row = result["buckets"][bucket]
        target = row["target"] if row["target"] is not None else "—"
        lines.append(
            f"| {bucket} | {row['mode']} | {row['baseline']} | {row['total']} "
            f"| {row['cap']} | {target} | {row['headroom']} | {row['status']} |"
        )
    lines.append("")
    if result["violations"]:
        lines.append("- **위반(FAIL)**: " + ", ".join(
            _violation_text(v) for v in result["violations"]
        ))
    if result["warnings"]:
        lines.append("- 경고(비차단): " + ", ".join(
            f"{w['bucket']} {w['current']}건 — 감축 목표 {w['target']}까지 "
            f"{w['gap']}건 남음(허용치 여유 {w['headroom']})"
            for w in result["warnings"]
        ))
    if not result["violations"] and not result["warnings"]:
        lines.append("- 모든 버킷이 기준선과 같거나 목표 이내 — 위반 0건.")
    lines.append(
        f"- 합계: gated {result['gated_total']}건(raw {result['raw_total']}건) · "
        f"cppcheck {environment['tools'].get('cppcheck') or '없음'}"
    )
    lines.append(
        f"- 정책: {policy.get('title', 'bucket_policy')} "
        f"(기준 커밋 {policy.get('baseline_commit', '-')})"
    )
    return "\n".join(lines) + "\n"


def _violation_text(v: dict[str, Any]) -> str:
    kind = v["kind"]
    if kind == "bucket_growth":
        return f"{v['bucket']} {v['baseline']}→{v['current']}(+{v['delta']})"
    if kind == "total_over_cap":
        return f"{v['bucket']} 총량 {v['cap']}→{v['current']}(+{v['delta']})"
    return (
        f"{v['bucket']} {v['kind']} {v['item']} {v['cap']}→{v['current']}"
        f"(+{v['delta']})"
    )


def run_bucket_counts() -> dict[str, Any]:
    """gate_static.py 의 repo 스캐너를 그대로 돌려 버킷별 집계를 만든다."""
    scanners = {
        "cppcheck": GS.scan_cpp_repo,
        "ruff": GS.scan_ruff_repo,
        "mypy": GS.scan_mypy_repo,
        "bandit": GS.scan_bandit_repo,
    }
    findings_by_tool: dict[str, Sequence[GS.Finding]] = {
        tool: scanners[tool]() for tool in TOOL_NAMES
    }
    return aggregate_bucket_findings(findings_by_tool)


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(description="래칫 버킷별 예산 게이트")
    ap.add_argument("--policy", default=str(DEFAULT_POLICY),
                    help="버킷 정책 JSON 경로")
    ap.add_argument("--json", dest="json_path", default=str(DEFAULT_JSON),
                    help="판정 JSON 출력 경로")
    ap.add_argument("--md", dest="md_path", default="",
                    help="마크다운 요약 경로(선택)")
    return ap


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    started = time.monotonic()
    environment = GS.collect_environment()
    missing = [t for t in TOOL_NAMES if environment["tools"].get(t) is None]
    if missing:
        print(f"[bucket-budget] 도구 없음: {', '.join(missing)}", file=sys.stderr)
        return 2

    policy_path = Path(args.policy)
    if not policy_path.is_absolute():
        policy_path = ROOT / policy_path
    if not policy_path.exists():
        print(f"[bucket-budget] 정책 없음: {policy_path}", file=sys.stderr)
        return 2
    policy = parse_policy_text(policy_path.read_text(encoding="utf-8"))

    current = run_bucket_counts()
    result = evaluate_policy(current, policy)
    md = bucket_budget_markdown(result, policy, environment)

    json_path = Path(args.json_path)
    if not json_path.is_absolute():
        json_path = ROOT / json_path
    json_path.parent.mkdir(parents=True, exist_ok=True)
    payload: dict[str, Any] = {
        "generated_at": dt.datetime.now(dt.UTC).isoformat(timespec="seconds"),
        "environment": environment,
        "policy": str(policy_path),
        "policy_title": policy.get("title"),
        "baseline_commit": policy.get("baseline_commit"),
        "seconds": round(time.monotonic() - started, 2),
        "current": current,
        **result,
    }
    json_path.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True),
        encoding="utf-8",
    )
    if args.md_path:
        md_path = Path(args.md_path)
        if not md_path.is_absolute():
            md_path = ROOT / md_path
        md_path.parent.mkdir(parents=True, exist_ok=True)
        md_path.write_text(md, encoding="utf-8")
    print(md)
    print(f"[bucket-budget] {result['verdict']} → {json_path} "
          f"({payload['seconds']} s)")
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
