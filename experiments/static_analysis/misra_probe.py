#!/usr/bin/env python3
"""cppcheck --addon=misra 참고 매핑 프로브 — 정적 분석 QA #4.

cppcheck 에 딸린 MISRA C 2012 애드온(``--addon=misra``)이 이 환경에서 실제로
실행되는지 확인하고, 수정본 샘플(``fixed_samples.c`` · ``advanced_fixed.c``)에
대한 규칙 ID별 위반 건수를 **참고 매핑**으로 남긴다.

  · MISRA 규칙 텍스트 파일은 MISRA 라이선스 때문에 저장소에 넣지 않는다.
    그래서 메시지는 ``misra violation (use --rule-texts=<file> to get proper output)``
    같은 일반 문구로만 나오고, 규칙 ID(``misra-c2012-8.4``)와 줄 번호만 쓸 수 있다.
  · cppcheck 버전에 애드온이 없거나 실행되지 않으면 그 사실(오류 줄)을 그대로 기록한다.
  · 판정(종료 코드)은 정보성이다 — 이 수치는 **MISRA 적합성 인증도, 규칙별 준수 판정도
    아니다**. cppcheck 가 검출된 규칙 ID만 보여 주는 참고 매핑이다.

    python3 experiments/static_analysis/misra_probe.py \\
        --json reports/static-analysis/misra-probe.json \\
        --md reports/static-analysis/misra-probe.md
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import re
import sys
from collections import Counter
from collections.abc import Sequence
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

# 사유: 스크립트로 직접 실행할 때 프로젝트 루트를 sys.path 에 넣은 뒤 불러온다.
from experiments.static_analysis import gate_static as GS  # noqa: E402

C_DIR = GS.C_DIR
DEFAULT_TARGETS: tuple[str, ...] = ("fixed_samples.c", "advanced_fixed.c")
DEFAULT_JSON = ROOT / "reports" / "static-analysis" / "misra-probe.json"
SCHEMA_VERSION = 1
MISRA_ID_PREFIX = "misra-c2012-"
TEMPLATE = "{file}:{line}:{severity}:{id}:{message}:{cwe}"
ADDON_MISSING_MARKERS: tuple[str, ...] = (
    "Did not find addon",
    "Failed to execute addon",
    "unrecognized command line option",
)
NOTICE = (
    "참고 매핑이며 MISRA C 2012 적합성 인증도 규칙별 준수 판정도 아니다. "
    "규칙 텍스트 파일이 없어 메시지는 일반 문구로만 나온다."
)
RULE_TEXTS_NOTE = (
    "MISRA 규칙 텍스트는 라이선스로 배포할 수 없어 저장소에 없다. "
    "cppcheck 2.x 에서 텍스트를 쓰려면 애드온 JSON 설정이나 "
    "cppcheck --dump → misra.py --rule-texts=<file> 경로가 따로 필요하다."
)

_MISRA_LINE_RE = re.compile(
    r"^(?P<file>.+?):(?P<line>\d+):(?P<severity>[a-z]+):"
    r"(?P<id>misra-c2012-[0-9]+(?:\.[0-9]+)*):(?P<message>.*?):(?P<cwe>\d+)$"
)


def parse_misra_lines(text: str) -> list[dict[str, Any]]:
    """cppcheck ``--template`` 한 줄 출력에서 MISRA 항목만 꺼낸다."""
    findings: list[dict[str, Any]] = []
    for raw in text.splitlines():
        match = _MISRA_LINE_RE.match(raw.strip())
        if match is None:
            continue
        findings.append({
            "file": match.group("file"),
            "line": int(match.group("line")),
            "severity": match.group("severity"),
            "rule": match.group("id"),
            "message": match.group("message"),
            "cwe": int(match.group("cwe")),
        })
    return findings


def addon_missing_reason(text: str) -> str | None:
    """애드온이 없거나 실행되지 않았을 때 cppcheck 가 남긴 오류 줄을 찾는다."""
    for line in text.splitlines():
        stripped = line.strip()
        if any(marker in stripped for marker in ADDON_MISSING_MARKERS):
            return stripped
    return None


def probe_file(
    path: Path, *, timeout: int = 300
) -> dict[str, Any]:
    """파일 하나에 cppcheck --addon=misra 를 돌려 참고 매핑 결과를 돌려준다."""
    cmd = GS.resolve_tool("cppcheck")
    if cmd is None:
        raise RuntimeError("cppcheck not found")
    target = path if path.is_absolute() else ROOT / path
    args = [
        *cmd,
        "--addon=misra",
        f"--enable={GS.CPPCHECK_ENABLE}",
        "--inline-suppr",
        "--suppress=missingIncludeSystem",
        "--quiet",
        f"--template={TEMPLATE}",
        str(target),
    ]
    proc = GS._run(args, timeout=timeout)
    output = "\n".join(part for part in (proc.stdout, proc.stderr) if part)
    missing = addon_missing_reason(output)
    findings = parse_misra_lines(output)
    try:
        rel = target.resolve().relative_to(ROOT.resolve()).as_posix()
    except ValueError:
        rel = target.as_posix()
    by_rule = Counter(item["rule"] for item in findings)
    first_message = findings[0]["message"] if findings else None
    return {
        "file": rel,
        "addon_available": missing is None,
        "addon_error": missing,
        "findings_total": len(findings),
        "distinct_rules": len(by_rule),
        "by_rule": dict(sorted(by_rule.items(), key=lambda kv: (-kv[1], kv[0]))),
        "message_sample": first_message,
    }


def probe_targets(
    targets: Sequence[Path], *, timeout: int = 300
) -> dict[str, Any]:
    """대상 파일들을 프로브해 하나의 리포트 payload 로 접는다."""
    rows = [probe_file(path, timeout=timeout) for path in targets]
    merged: Counter[str] = Counter()
    for row in rows:
        merged.update(row["by_rule"])
    available = [row for row in rows if row["addon_available"]]
    errors = [row["addon_error"] for row in rows if row["addon_error"]]
    return {
        "schema_version": SCHEMA_VERSION,
        "generated_at": dt.datetime.now(dt.UTC).isoformat(timespec="seconds"),
        "cppcheck_version": GS.tool_version("cppcheck"),
        "addon": "--addon=misra (cppcheck 동봉 MISRA C 2012 애드온)",
        "addon_available": bool(rows) and len(available) == len(rows),
        "addon_error": errors[0] if errors else None,
        "rule_texts": {"provided": False, "note": RULE_TEXTS_NOTE},
        "notice": NOTICE,
        "targets": rows,
        "totals": {
            "findings_total": sum(row["findings_total"] for row in rows),
            "distinct_rules": len(merged),
            "by_rule": dict(
                sorted(merged.items(), key=lambda kv: (-kv[1], kv[0]))
            ),
        },
    }


def _fmt_counts(counts: dict[str, int]) -> str:
    if not counts:
        return "-"
    return " · ".join(f"{key} {value}" for key, value in counts.items())


def probe_markdown(payload: dict[str, Any]) -> str:
    """CI Step Summary·기록용 마크다운 요약."""
    lines = ["### cppcheck --addon=misra 참고 매핑 (정보성 · 인증 아님)", ""]
    lines.append(
        f"- cppcheck: {payload.get('cppcheck_version') or '없음'} · "
        f"애드온 사용 가능: {'예' if payload['addon_available'] else '아니오'}"
    )
    if payload.get("addon_error"):
        lines.append(f"- 애드온 오류: {payload['addon_error']}")
    lines.append(
        "- 규칙 텍스트: 미제공 — 메시지는 일반 문구"
        "(`use --rule-texts=<file> to get proper output`)로만 나온다."
    )
    lines.append("")
    if payload["targets"]:
        lines.append("| 대상 | 위반(참고) | 서로 다른 규칙 | 규칙별 |")
        lines.append("|---|---|---|---|")
        for row in payload["targets"]:
            name = Path(row["file"]).name
            lines.append(
                f"| {name} | {row['findings_total']} | {row['distinct_rules']} "
                f"| {_fmt_counts(row['by_rule'])} |"
            )
        lines.append("")
        totals = payload["totals"]
        lines.append(
            f"- 합계: {totals['findings_total']}건 · 서로 다른 규칙 "
            f"{totals['distinct_rules']}개"
        )
    lines.append(f"- 주의: {payload['notice']}")
    return "\n".join(lines) + "\n"


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(
        description="cppcheck --addon=misra 참고 매핑 프로브 (정보성 · 비차단)"
    )
    ap.add_argument(
        "--target", action="append", default=None,
        help="C 샘플 경로(기본: fixed_samples.c · advanced_fixed.c, 저장소 루트 기준)",
    )
    ap.add_argument(
        "--json", dest="json_path", default=str(DEFAULT_JSON), help="결과 JSON 경로"
    )
    ap.add_argument("--md", dest="md_path", default="", help="마크다운 요약 경로(선택)")
    return ap


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if GS.resolve_tool("cppcheck") is None:
        print("[misra-probe] cppcheck 없음", file=sys.stderr)
        return 2
    names = tuple(args.target) if args.target else DEFAULT_TARGETS
    targets = [
        Path(name) if Path(name).is_absolute() else C_DIR / name
        for name in names
    ]
    payload = probe_targets(targets)

    json_path = Path(args.json_path)
    if not json_path.is_absolute():
        json_path = ROOT / json_path
    json_path.parent.mkdir(parents=True, exist_ok=True)
    json_path.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True),
        encoding="utf-8",
    )
    md_text = probe_markdown(payload)
    if args.md_path:
        md_path = Path(args.md_path)
        if not md_path.is_absolute():
            md_path = ROOT / md_path
        md_path.parent.mkdir(parents=True, exist_ok=True)
        md_path.write_text(md_text, encoding="utf-8")
    print(md_text)
    state = "사용 가능" if payload["addon_available"] else "사용 불가(한계 기록)"
    print(f"[misra-probe] {state} · {json_path} · 정보성(exit 0)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
