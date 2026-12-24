#!/usr/bin/env python3
"""범위 밖 레거시 억제 주석 분류 리포트 — 정적 분석 QA #4.

``suppression_ledger.py --repo-audit`` 이 정보성으로 세는 관리 범위 밖 레거시
억제 주석(2026-12-24 QA #12 기준 14건 · 10파일, 모두 ruff, 사유 14/14)을 규칙 ID · 디렉터리 버킷 ·
사유 유무로 집계하고, 점진 등록 우선순위(웨이브)를 매긴 JSON/마크다운을 만든다.

비차단 감사 도구다 — 판정(종료 코드)은 항상 0 이고 레거시 코드를 고치지 않는다.

    python3 experiments/static_analysis/legacy_suppressions_report.py \\
        --json reports/static-analysis/legacy-suppressions.json \\
        --md reports/static-analysis/legacy-suppressions.md
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import re
import sys
from collections import Counter, defaultdict
from collections.abc import Sequence
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

# 사유: 스크립트로 직접 실행할 때 프로젝트 루트를 sys.path 에 넣은 뒤 불러온다.
from experiments.static_analysis import suppression_ledger as SL  # noqa: E402

DEFAULT_SCOPE: tuple[str, ...] = ("experiments/static_analysis",)
DEFAULT_JSON = ROOT / "reports" / "static-analysis" / "legacy-suppressions.json"
KST = dt.timezone(dt.timedelta(hours=9))
SCHEMA_VERSION = 1
DEFAULT_TOP_FILES = 10

_DIRECTIVE_RE = re.compile(
    r"#\s*(?:noqa|nosec)\b\s*:?\s*[A-Za-z0-9_, \t]*|type:\s*ignore(?:\[[^\]]*\])?"
)
_SPLIT_RE = re.compile(r"[\s:,()#\-]+")
_CODE_TOKEN_RE = re.compile(r"^[A-Za-z]+[0-9]+$")


@dataclass(frozen=True)
class RulePolicy:
    """규칙 하나의 점진 등록 정책 — 분류 · 위험 · 작업량 · 웨이브 · 메모."""

    category: str
    risk: str
    effort: str
    wave: int
    note: str


# 웨이브 1: 기계적·저위험 → 2: 예외·정확성 검토 → 3: 설계 검토(비공개 멤버).
RULE_POLICY: dict[str, RulePolicy] = {
    "E402": RulePolicy(
        "import_placement", "low", "mechanical", 1,
        "import 를 파일 상단으로 올리거나 sys.path 부트스트랩을 헬퍼로 분리한다.",
    ),
    "E731": RulePolicy(
        "style", "low", "mechanical", 1,
        "lambda 대입을 def 문으로 바꾼다.",
    ),
    "BLE001": RulePolicy(
        "exception_handling", "medium", "review", 2,
        "무엇을 잡아야 하는지 확인하고 구체 예외로 좁힌다.",
    ),
    "B018": RulePolicy(
        "correctness", "medium", "review", 2,
        "의도한 표현식인지 확인한 뒤 제거하거나 대입한다.",
    ),
    "SLF001": RulePolicy(
        "encapsulation", "low", "review", 3,
        "비공개 멤버 접근을 공개 API 로 바꿀지 검토한다.",
    ),
}
DEFAULT_POLICY = RulePolicy(
    "other", "unknown", "review", 3, "규칙을 확인한 뒤 분류한다."
)
WAVE_TITLES: dict[int, str] = {
    1: "빠른 승리 (기계적·저위험)",
    2: "예외·정확성 검토 필요",
    3: "설계 검토 (비공개 멤버)",
}


def policy_for(rule_id: str) -> RulePolicy:
    """규칙 ID 에 해당하는 정책(모르는 규칙은 기본 정책)을 돌려준다."""
    return RULE_POLICY.get(rule_id, DEFAULT_POLICY)


def directory_bucket(file: str) -> str:
    """파일 경로를 디렉터리 버킷으로 접는다.

    ``experiments/wireless/day25/x.py`` → ``experiments/wireless`` ·
    ``experiments/gate.py`` → ``experiments`` · ``tests/unit/x.py`` → ``tests/unit``.
    """
    parts = Path(file).parts
    if len(parts) >= 3:
        return "/".join(parts[:2])
    if len(parts) == 2:
        return parts[0]
    return "."


def has_reason(text: str) -> bool:
    """억제 주석에 규칙 코드·type: ignore 말고 사람이 쓴 사유·설명이 붙었는지 본다."""
    cleaned = _DIRECTIVE_RE.sub(" ", text)
    tokens = [tok for tok in _SPLIT_RE.split(cleaned) if tok]
    return any(not _CODE_TOKEN_RE.match(tok) for tok in tokens)


def out_of_scope_directives(
    root: Path, managed_scope: Sequence[str] = DEFAULT_SCOPE
) -> list[SL.SuppressionDirective]:
    """관리 범위 밖 레거시 억제 주석 목록(대장 대조 없이 정보성)."""
    return SL.out_of_scope_directives(root, managed_scope)


def _share(count: int, total: int) -> float:
    if total <= 0:
        return 0.0
    return round(count / total, 4)


def build_report(
    directives: Sequence[SL.SuppressionDirective],
    *,
    generated_on: str,
    top_files: int = DEFAULT_TOP_FILES,
) -> dict[str, Any]:
    """억제 주석 목록을 규칙·버킷·웨이브로 집계한 리포트 payload 를 만든다."""
    total = len(directives)
    by_tool = Counter(d.tool for d in directives)
    rule_counts = Counter(d.rule_id for d in directives)
    rule_files: dict[str, set[str]] = defaultdict(set)
    rule_reasons: Counter[str] = Counter()
    bucket_counts = Counter(directory_bucket(d.file) for d in directives)
    bucket_rules: dict[str, Counter[str]] = defaultdict(Counter)
    file_counts = Counter(d.file for d in directives)
    file_rules: dict[str, Counter[str]] = defaultdict(Counter)
    with_reason = 0
    for directive in directives:
        rule_files[directive.rule_id].add(directive.file)
        if has_reason(directive.text):
            with_reason += 1
            rule_reasons[directive.rule_id] += 1
        bucket = directory_bucket(directive.file)
        bucket_rules[bucket][directive.rule_id] += 1
        file_rules[directive.file][directive.rule_id] += 1

    by_rule: dict[str, dict[str, Any]] = {}
    for rule_id, count in sorted(rule_counts.items(), key=lambda kv: (-kv[1], kv[0])):
        policy = policy_for(rule_id)
        reason_count = int(rule_reasons.get(rule_id, 0))
        by_rule[rule_id] = {
            "count": count,
            "files": len(rule_files[rule_id]),
            "share": _share(count, total),
            "with_reason": reason_count,
            "without_reason": count - reason_count,
            "wave": policy.wave,
            "category": policy.category,
            "risk": policy.risk,
            "effort": policy.effort,
            "note": policy.note,
        }

    by_bucket = [
        {
            "bucket": bucket,
            "count": count,
            "share": _share(count, total),
            "rules": dict(
                sorted(bucket_rules[bucket].items(), key=lambda kv: (-kv[1], kv[0]))
            ),
        }
        for bucket, count in sorted(
            bucket_counts.items(), key=lambda kv: (-kv[1], kv[0])
        )
    ]

    waves: list[dict[str, Any]] = []
    for wave_no in sorted(WAVE_TITLES):
        rules = sorted(
            rule for rule in rule_counts if policy_for(rule).wave == wave_no
        )
        wave_total = sum(rule_counts[rule] for rule in rules)
        wave_buckets: Counter[str] = Counter()
        for bucket, rules_in_bucket in bucket_rules.items():
            for rule in rules:
                wave_buckets[bucket] += rules_in_bucket.get(rule, 0)
        waves.append({
            "wave": wave_no,
            "title": WAVE_TITLES[wave_no],
            "total": wave_total,
            "share": _share(wave_total, total),
            "rules": rules,
            "buckets": [
                {"bucket": bucket, "count": count}
                for bucket, count in sorted(
                    wave_buckets.items(), key=lambda kv: (-kv[1], kv[0])
                )
                if count > 0
            ],
        })

    top = [
        {"file": file, "count": count, "rules": dict(sorted(file_rules[file].items()))}
        for file, count in sorted(file_counts.items(), key=lambda kv: (-kv[1], kv[0]))
    ]

    return {
        "schema_version": SCHEMA_VERSION,
        "generated_on": generated_on,
        "informational": True,
        "scope_managed": list(DEFAULT_SCOPE),
        "total": total,
        "files": len(file_counts),
        "by_tool": dict(sorted(by_tool.items())),
        "reason_coverage": {
            "with_reason": with_reason,
            "without_reason": total - with_reason,
        },
        "by_rule": by_rule,
        "by_bucket": by_bucket,
        "waves": waves,
        "top_files": top[:top_files],
        "top_files_total": len(top),
    }


def _pct(share: float) -> str:
    return f"{share * 100:.1f}%"


def _fmt_counts(counts: dict[str, int]) -> str:
    if not counts:
        return "-"
    return " · ".join(f"{key} {value}" for key, value in counts.items())


def report_markdown(payload: dict[str, Any]) -> str:
    """CI Step Summary·기록용 마크다운 요약."""
    lines = ["### 범위 밖 레거시 억제 주석 분류 (정보성 · 비차단)", ""]
    lines.append("| 항목 | 값 |")
    lines.append("|---|---|")
    lines.append(
        f"| 범위 밖 억제 | {payload['total']}건 · {payload['files']}파일 "
        f"({_fmt_counts(payload['by_tool'])}) |"
    )
    coverage = payload["reason_coverage"]
    lines.append(
        f"| 사유 있음 / 없음 | {coverage['with_reason']} "
        f"/ {coverage['without_reason']} |"
    )
    rule_summary = {rule: row["count"] for rule, row in payload["by_rule"].items()}
    lines.append(f"| 규칙 | {_fmt_counts(rule_summary)} |")
    lines.append("")
    lines.append("| 규칙 | 건수 | 파일 | 사유 | 분류 | 위험 | 작업 | 웨이브 |")
    lines.append("|---|---|---|---|---|---|---|---|")
    for rule, row in payload["by_rule"].items():
        lines.append(
            f"| {rule} | {row['count']} | {row['files']} "
            f"| {row['with_reason']}/{row['count']} | {row['category']} "
            f"| {row['risk']} | {row['effort']} | {row['wave']} |"
        )
    lines.append("")
    lines.append("| 웨이브 | 내용 | 건수 | 비중 | 규칙 | 디렉터리 버킷 |")
    lines.append("|---|---|---|---|---|---|")
    for wave in payload["waves"]:
        buckets = {item["bucket"]: item["count"] for item in wave["buckets"]}
        rules = " · ".join(wave["rules"]) or "-"
        lines.append(
            f"| {wave['wave']} | {wave['title']} | {wave['total']} "
            f"| {_pct(wave['share'])} | {rules} | {_fmt_counts(buckets)} |"
        )
    lines.append("")
    lines.append(
        "- 점진 등록 순서: 웨이브 1 은 기계적으로 고칠 수 있는 규칙부터, "
        "웨이브 2·3 은 코드 의미 확인이 필요한 규칙이라 파일 단위로 하나씩 "
        "대장(`suppressions.json`)에 사유·만료일과 함께 올린다."
    )
    lines.append(
        "- 지금은 대장이 관리 범위(`experiments/static_analysis`)만 차단하므로 "
        "이 리포트는 차단하지 않는다(레거시 코드는 고치지 않는다)."
    )
    return "\n".join(lines) + "\n"


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(
        description="범위 밖 레거시 억제 주석 분류 리포트 (정보성 · 비차단)"
    )
    ap.add_argument(
        "--root", default=str(ROOT), help="저장소 루트(경로 기준)"
    )
    ap.add_argument(
        "--scope", action="append", default=None,
        help="관리 범위 경로(기본: experiments/static_analysis · 여러 번 지정)",
    )
    ap.add_argument(
        "--json", dest="json_path", default=str(DEFAULT_JSON), help="결과 JSON 경로"
    )
    ap.add_argument("--md", dest="md_path", default="", help="마크다운 요약 경로(선택)")
    ap.add_argument(
        "--top", type=int, default=DEFAULT_TOP_FILES, help="상위 파일 개수(기본 10)"
    )
    return ap


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    root = Path(args.root).resolve()
    scope = tuple(args.scope) if args.scope else DEFAULT_SCOPE
    directives = out_of_scope_directives(root, scope)
    generated_on = dt.datetime.now(KST).isoformat(timespec="seconds")
    payload = build_report(directives, generated_on=generated_on, top_files=args.top)
    payload["scope_managed"] = list(scope)

    json_path = Path(args.json_path)
    if not json_path.is_absolute():
        json_path = root / json_path
    json_path.parent.mkdir(parents=True, exist_ok=True)
    json_path.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True),
        encoding="utf-8",
    )
    md_text = report_markdown(payload)
    if args.md_path:
        md_path = Path(args.md_path)
        if not md_path.is_absolute():
            md_path = root / md_path
        md_path.parent.mkdir(parents=True, exist_ok=True)
        md_path.write_text(md_text, encoding="utf-8")
    print(md_text)
    print(f"[legacy-suppressions] {payload['total']}건 · {json_path} · 정보성(exit 0)")
    return 0


def _policy_as_dict(rule_id: str) -> dict[str, Any]:
    """테스트·디버그용: 규칙 정책을 dict 로 돌려준다."""
    return asdict(policy_for(rule_id))


if __name__ == "__main__":
    raise SystemExit(main())
