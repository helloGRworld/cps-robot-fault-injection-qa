#!/usr/bin/env python3
"""오탐 억제 관리 대장(suppression ledger) CI 게이트 — 정적 분석 QA #3.

코드 안의 모든 억제 주석(``cppcheck-suppress`` · ``# noqa`` · ``# nosec``)을
자동으로 스캔해 ``suppressions.json`` 대장과 대조한다. 하나라도 어긋나면 종료 코드 1.

  · 미등록 : 코드에 있는데 대장에 없는 억제 주석          → unregistered
  · 만료   : expires_on 이 오늘보다 앞선 대장 항목          → expired
  · 사유   : reason 이 비어 있는 항목                       → missing_reason
  · 누락   : owner·expires_on·file·tool·rule_id 가 빈칸     → missing_field
  · 날짜   : expires_on·created_on 이 ISO 날짜가 아님       → invalid_date
  · stale  : 대장에만 있고 코드에서 사라진(또는 중복) 항목  → stale
  · TTL    : created_on→expires_on 이 ttl_limit_days 초과   → ttl_exceeded

관리 범위(scope)는 대장의 ``scope`` 목록이다. ``--repo-audit`` 은 범위 밖 레거시
코드의 억제 주석을 정보성으로만 세고 판정에는 반영하지 않는다(비차단).

    python3 experiments/static_analysis/suppression_ledger.py \
        --json reports/static-analysis/suppression-ledger.json \
        --md reports/static-analysis/suppression-ledger.md
"""

from __future__ import annotations

import argparse
import datetime as dt
import io
import json
import re
import sys
import tokenize
from collections import Counter
from collections.abc import Sequence
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
DEFAULT_LEDGER = HERE / "suppressions.json"
DEFAULT_JSON = ROOT / "reports" / "static-analysis" / "suppression-ledger.json"
KST = dt.timezone(dt.timedelta(hours=9))

PY_EXTS = frozenset({".py"})
C_EXTS = frozenset({".c", ".h", ".cc", ".cpp", ".cxx", ".hpp", ".hh"})
CODE_EXTS = PY_EXTS | C_EXTS
EXCLUDE_DIRS = frozenset({
    ".git", ".venv", "venv", "__pycache__", "node_modules", "reports",
    ".local", ".mypy_cache", ".pytest_cache", "build", "dist",
})

_NOQA_RE = re.compile(r"#\s*noqa\b(?:\s*:\s*([A-Za-z0-9_, \t]+))?")
_NOSEC_RE = re.compile(r"#\s*nosec\b(?:[ \t]+([A-Za-z0-9_, \t]+))?")
_CPPCHECK_RE = re.compile(r"cppcheck-suppress(?:\[|\s+)([A-Za-z0-9_]+)")
_CODE_RE = re.compile(r"^[A-Za-z]+[0-9]+$")
VIOLATION_KINDS = (
    "unregistered", "expired", "missing_reason", "missing_field",
    "invalid_date", "stale", "ttl_exceeded", "invalid_entry",
)


@dataclass(frozen=True)
class SuppressionDirective:
    """코드에서 찾은 억제 주석 하나(규칙 ID 하나당 하나)."""

    file: str
    line: int
    tool: str
    rule_id: str
    text: str

    def key(self) -> tuple[str, str, str]:
        return (self.file, self.tool, self.rule_id)


@dataclass(frozen=True)
class Violation:
    """대장 대조에서 나온 위반 하나."""

    kind: str
    file: str
    line: int | None
    tool: str
    rule_id: str
    detail: str


# ── 스캐너(순수 함수: 단위 테스트 대상) ─────────────────────────────────────

def parse_codes(raw: str | None) -> list[str]:
    """noqa·nosec 뒤의 규칙 코드 목록을 꺼낸다. 코드가 없으면 ALL(전체 억제)."""
    if raw is None:
        return ["ALL"]
    tokens = [tok.strip().upper() for tok in re.split(r"[,\s]+", raw) if tok.strip()]
    valid = [tok for tok in tokens if _CODE_RE.match(tok)]
    return valid or ["ALL"]


def scan_python_text(text: str, rel_path: str) -> list[SuppressionDirective]:
    """Python 소스의 COMMENT 토큰에서만 noqa·nosec 억제를 찾는다(문자열 제외)."""
    out: list[SuppressionDirective] = []
    try:
        tokens = list(tokenize.generate_tokens(io.StringIO(text).readline))
    except (tokenize.TokenError, IndentationError):
        return out
    for tok in tokens:
        if tok.type != tokenize.COMMENT:
            continue
        comment = tok.string
        lineno = tok.start[0]
        for match in _NOQA_RE.finditer(comment):
            for rule in parse_codes(match.group(1)):
                out.append(
                    SuppressionDirective(
                        rel_path, lineno, "ruff", rule, comment.strip()
                    )
                )
        for match in _NOSEC_RE.finditer(comment):
            for rule in parse_codes(match.group(1)):
                out.append(
                    SuppressionDirective(
                        rel_path, lineno, "bandit", rule, comment.strip()
                    )
                )
    return out


def c_comment_part(line: str) -> str | None:
    """C/C++ 한 줄에서 문자열·문자 리터럴 바깥의 주석 부분을 돌려준다."""
    quote: str | None = None
    escaped = False
    i = 0
    while i < len(line):
        ch = line[i]
        if quote is not None:
            if escaped:
                escaped = False
            elif ch == "\\":
                escaped = True
            elif ch == quote:
                quote = None
            i += 1
            continue
        if ch in ("\"", "'"):
            quote = ch
            i += 1
            continue
        if line.startswith("//", i) or line.startswith("/*", i):
            return line[i:]
        i += 1
    return None


def scan_c_text(text: str, rel_path: str) -> list[SuppressionDirective]:
    """C/C++ 소스의 주석에서만 cppcheck-suppress 억제를 찾는다(문자열 제외)."""
    out: list[SuppressionDirective] = []
    for lineno, line in enumerate(text.splitlines(), 1):
        if "cppcheck-suppress" not in line:
            continue
        comment = c_comment_part(line)
        if comment is None:
            continue
        for match in _CPPCHECK_RE.finditer(comment):
            out.append(
                SuppressionDirective(
                    rel_path, lineno, "cppcheck", match.group(1), comment.strip()
                )
            )
    return out


def scan_file(path: Path, root: Path) -> list[SuppressionDirective]:
    """파일 하나를 확장자에 맞는 스캐너로 훑는다."""
    try:
        rel = path.resolve().relative_to(root.resolve()).as_posix()
        text = path.read_text(encoding="utf-8", errors="replace")
    except (OSError, ValueError):
        return []
    suffix = path.suffix.lower()
    if suffix in PY_EXTS:
        return scan_python_text(text, rel)
    if suffix in C_EXTS:
        return scan_c_text(text, rel)
    return []


def iter_scope_files(
    root: Path, scope: Sequence[str], exclude_dirs: frozenset[str] = EXCLUDE_DIRS
) -> list[Path]:
    """scope 목록의 파일·디렉터리를 훑어 소스 파일만 모은다(중복 제거)."""
    base = root.resolve()
    files: list[Path] = []
    seen: set[Path] = set()
    for item in scope:
        target = (base / item).resolve()
        if target.is_file():
            if target.suffix.lower() in CODE_EXTS and target not in seen:
                seen.add(target)
                files.append(target)
            continue
        if not target.is_dir():
            continue
        for path in sorted(target.rglob("*")):
            if not path.is_file() or path.suffix.lower() not in CODE_EXTS:
                continue
            try:
                rel_parts = path.resolve().relative_to(base).parts
            except ValueError:
                continue
            if any(part in exclude_dirs for part in rel_parts):
                continue
            resolved = path.resolve()
            if resolved in seen:
                continue
            seen.add(resolved)
            files.append(path)
    return files


def scan_scope(root: Path, scope: Sequence[str]) -> list[SuppressionDirective]:
    """scope 아래 모든 억제 주석을 모아 정렬해 돌려준다."""
    found: list[SuppressionDirective] = []
    for path in iter_scope_files(root, scope):
        found.extend(scan_file(path, root))
    found.sort(key=lambda d: (d.file, d.line, d.tool, d.rule_id))
    return found


# ── 대장 대조 ────────────────────────────────────────────────────────────────

def _text(raw: dict[str, Any], key: str) -> str:
    value = raw.get(key, "")
    return value.strip() if isinstance(value, str) else ""


def _parse_date(text: str) -> dt.date | None:
    if not text:
        return None
    try:
        return dt.date.fromisoformat(text)
    except ValueError:
        return None


def evaluate(
    ledger: dict[str, Any],
    directives: Sequence[SuppressionDirective],
    today: dt.date,
    scope: Sequence[str],
) -> dict[str, Any]:
    """코드의 억제 주석과 대장을 대조해 위반 목록과 요약을 만든다."""
    raw_entries = ledger.get("entries", [])
    if not isinstance(raw_entries, list):
        raw_entries = []
    raw_policy = ledger.get("policy", {})
    policy: dict[str, Any] = raw_policy if isinstance(raw_policy, dict) else {}
    ttl_raw = policy.get("ttl_limit_days")
    ttl_limit = ttl_raw if isinstance(ttl_raw, int) else None

    remaining = Counter(d.key() for d in directives)
    violations: list[Violation] = []
    entry_rows: list[dict[str, Any]] = []

    for idx, raw in enumerate(raw_entries):
        if not isinstance(raw, dict):
            violations.append(
                Violation("invalid_entry", "", None, "", "", f"entries[{idx}] 형식 아님")
            )
            continue
        entry_id = _text(raw, "id")
        tool = _text(raw, "tool")
        rule_id = _text(raw, "rule_id")
        file_ref = _text(raw, "file").replace("\\", "/")
        reason = _text(raw, "reason")
        owner = _text(raw, "owner")
        expires_on = _text(raw, "expires_on")
        created_on = _text(raw, "created_on")
        label = entry_id or f"entries[{idx}]"
        statuses: list[str] = []

        required = (
            ("file", file_ref), ("tool", tool), ("rule_id", rule_id),
            ("owner", owner), ("expires_on", expires_on),
        )
        missing = [name for name, value in required if not value]
        if missing:
            violations.append(
                Violation(
                    "missing_field", file_ref, None, tool, rule_id,
                    f"빈 필수 필드: {', '.join(missing)} · id={label}",
                )
            )
            statuses.append("missing_field")
        if not reason:
            violations.append(
                Violation(
                    "missing_reason", file_ref, None, tool, rule_id,
                    f"사유(reason) 누락 · id={label}",
                )
            )
            statuses.append("missing_reason")

        expires_date = _parse_date(expires_on) if expires_on else None
        if expires_on and expires_date is None:
            violations.append(
                Violation(
                    "invalid_date", file_ref, None, tool, rule_id,
                    f"expires_on 이 ISO 날짜가 아님: {expires_on} · id={label}",
                )
            )
            statuses.append("invalid_date")
        created_date = _parse_date(created_on) if created_on else None
        if created_on and created_date is None:
            violations.append(
                Violation(
                    "invalid_date", file_ref, None, tool, rule_id,
                    f"created_on 이 ISO 날짜가 아님: {created_on} · id={label}",
                )
            )
            statuses.append("invalid_date")

        has_key = bool(file_ref and tool and rule_id)
        key = (file_ref, tool, rule_id)
        matched = False
        if has_key and remaining.get(key, 0) > 0:
            remaining[key] -= 1
            matched = True
            if expires_date is not None and expires_date < today:
                overdue = (today - expires_date).days
                violations.append(
                    Violation(
                        "expired", file_ref, None, tool, rule_id,
                        f"만료일 {expires_on} 이 {overdue}일 지났다 · id={label}",
                    )
                )
                statuses.append("expired")
            if (
                ttl_limit is not None
                and created_date is not None
                and expires_date is not None
                and (expires_date - created_date).days > ttl_limit
            ):
                ttl_days = (expires_date - created_date).days
                violations.append(
                    Violation(
                        "ttl_exceeded", file_ref, None, tool, rule_id,
                        f"TTL {ttl_days}일 > 상한 {ttl_limit}일 · id={label}",
                    )
                )
                statuses.append("ttl_exceeded")
        elif has_key:
            violations.append(
                Violation(
                    "stale", file_ref, None, tool, rule_id,
                    f"코드에서 사라졌거나 중복 등록된 항목 · id={label}",
                )
            )
            statuses.append("stale")

        entry_rows.append({
            "id": entry_id,
            "tool": tool,
            "rule_id": rule_id,
            "file": file_ref,
            "owner": owner,
            "created_on": created_on,
            "expires_on": expires_on,
            "matched": matched,
            "status": "ok" if not statuses else ",".join(statuses),
        })

    for directive in directives:
        key = directive.key()
        if remaining.get(key, 0) > 0:
            remaining[key] -= 1
            violations.append(
                Violation(
                    "unregistered", directive.file, directive.line,
                    directive.tool, directive.rule_id,
                    "대장에 없는 억제 주석(무단 억제)",
                )
            )

    violations.sort(
        key=lambda v: (v.file, v.line if v.line is not None else 0, v.kind, v.rule_id)
    )
    kind_counts = Counter(v.kind for v in violations)
    by_tool = Counter(d.tool for d in directives)
    by_file = Counter(d.file for d in directives)
    return {
        "ok": not violations,
        "today": today.isoformat(),
        "scope": list(scope),
        "directives_total": len(directives),
        "entries_total": len(raw_entries),
        "matched_total": sum(1 for row in entry_rows if row["matched"]),
        "by_tool": dict(sorted(by_tool.items())),
        "by_file": dict(sorted(by_file.items())),
        "violation_counts": dict(sorted(kind_counts.items())),
        "violations": [asdict(v) for v in violations],
        "entries": entry_rows,
        "policy": {"ttl_limit_days": ttl_limit},
    }


def check_ledger(root: Path, ledger: dict[str, Any], today: dt.date) -> dict[str, Any]:
    """대장의 scope 를 스캔해 대장과 대조한다."""
    scope_raw = ledger.get("scope", [])
    scope = [str(item) for item in scope_raw] if isinstance(scope_raw, list) else []
    directives = scan_scope(root, scope)
    return evaluate(ledger, directives, today, scope)


def out_of_scope_directives(
    root: Path, scope: Sequence[str]
) -> list[SuppressionDirective]:
    """관리 범위 밖(레거시) 억제 주석 목록 — 관리 범위와 같은 키는 차례대로 소비한다."""
    managed = scan_scope(root, scope)
    everything = scan_scope(root, ["."])
    managed_keys = Counter((d.file, d.tool, d.rule_id) for d in managed)
    rest: list[SuppressionDirective] = []
    for directive in everything:
        key = (directive.file, directive.tool, directive.rule_id)
        if managed_keys[key] > 0:
            managed_keys[key] -= 1
            continue
        rest.append(directive)
    return rest


def repo_audit(root: Path, scope: Sequence[str]) -> dict[str, Any]:
    """관리 범위 밖 레거시 코드의 억제 주석 수(정보성, 비차단)."""
    managed = scan_scope(root, scope)
    everything = scan_scope(root, ["."])
    rest = out_of_scope_directives(root, scope)
    out_tool = Counter(d.tool for d in rest)
    out_files = {d.file for d in rest}
    return {
        "managed_total": len(managed),
        "all_total": len(everything),
        "out_of_scope_total": len(rest),
        "out_of_scope_files": len(out_files),
        "out_of_scope_by_tool": dict(sorted(out_tool.items())),
    }


# ── 요약 출력 ────────────────────────────────────────────────────────────────

def _fmt_counts(counts: dict[str, int]) -> str:
    if not counts:
        return "-"
    return " · ".join(f"{key} {value}" for key, value in counts.items())


def ledger_markdown(result: dict[str, Any]) -> str:
    """CI Step Summary·블로그 수치 대조용 마크다운 요약."""
    verdict = "PASS" if result["ok"] else "FAIL"
    scope_text = ", ".join(str(item) for item in result["scope"]) or "-"
    lines = [f"### 오탐 억제 관리 대장 (suppression ledger) — {verdict}", ""]
    lines.append("| 항목 | 값 |")
    lines.append("|---|---|")
    lines.append(f"| 관리 범위 | {scope_text} |")
    lines.append(
        f"| 코드 억제 주석 | {result['directives_total']}건 "
        f"({_fmt_counts(result['by_tool'])}) |"
    )
    lines.append(
        f"| 대장 항목 | {result['entries_total']}건 "
        f"(일치 {result['matched_total']}건) |"
    )
    counts = result["violation_counts"]
    vtext = " / ".join(f"{kind} {counts.get(kind, 0)}" for kind in VIOLATION_KINDS)
    lines.append(f"| 위반 | {vtext} |")
    audit = result.get("repo_audit")
    if isinstance(audit, dict):
        lines.append(
            f"| 관리 범위 밖(정보성) | {audit['out_of_scope_total']}건 · "
            f"{audit['out_of_scope_files']}파일 "
            f"({_fmt_counts(audit['out_of_scope_by_tool'])}) |"
        )
    violations = result["violations"]
    if violations:
        lines.append("")
        lines.append("| 종류 | 파일 | 행 | 도구 | 규칙 | 내용 |")
        lines.append("|---|---|---|---|---|---|")
        for item in violations[:50]:
            row_line = item["line"] if item["line"] is not None else "-"
            lines.append(
                f"| {item['kind']} | {item['file'] or '-'} | {row_line} "
                f"| {item['tool'] or '-'} | {item['rule_id'] or '-'} "
                f"| {item['detail']} |"
            )
    return "\n".join(lines) + "\n"


# ── 진입점 ───────────────────────────────────────────────────────────────────

def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(
        description="오탐 억제 관리 대장(suppression ledger) CI 게이트"
    )
    ap.add_argument("--ledger", default=str(DEFAULT_LEDGER), help="대장 JSON 경로")
    ap.add_argument(
        "--root", default=str(ROOT), help="저장소 루트(대장 scope 상대경로 기준)"
    )
    ap.add_argument(
        "--today", default="", help="오늘 날짜 YYYY-MM-DD (기본: KST 오늘)"
    )
    ap.add_argument(
        "--json", dest="json_path", default=str(DEFAULT_JSON), help="결과 JSON 경로"
    )
    ap.add_argument("--md", dest="md_path", default="", help="마크다운 요약 경로(선택)")
    ap.add_argument(
        "--repo-audit", action="store_true",
        help="관리 범위 밖 레거시 억제 주석을 정보성으로 센다",
    )
    return ap


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    root = Path(args.root).resolve()
    ledger_path = Path(args.ledger)
    if not ledger_path.is_absolute():
        ledger_path = root / ledger_path
    if not ledger_path.exists():
        print(f"[suppression-ledger] 대장 없음: {ledger_path}", file=sys.stderr)
        return 2
    try:
        ledger = json.loads(ledger_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        print(f"[suppression-ledger] 대장 읽기 실패: {exc}", file=sys.stderr)
        return 2
    if not isinstance(ledger, dict):
        print("[suppression-ledger] 대장 최상위는 JSON 객체여야 한다", file=sys.stderr)
        return 2
    if args.today:
        try:
            today = dt.date.fromisoformat(args.today)
        except ValueError:
            print(
                f"[suppression-ledger] --today 형식 오류: {args.today}", file=sys.stderr
            )
            return 2
    else:
        today = dt.datetime.now(KST).date()

    result = check_ledger(root, ledger, today)
    result["generated_at"] = dt.datetime.now(KST).isoformat(timespec="seconds")
    if args.repo_audit:
        result["repo_audit"] = repo_audit(root, [str(item) for item in result["scope"]])

    json_path = Path(args.json_path)
    if not json_path.is_absolute():
        json_path = root / json_path
    json_path.parent.mkdir(parents=True, exist_ok=True)
    json_path.write_text(
        json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True),
        encoding="utf-8",
    )
    md_text = ledger_markdown(result)
    if args.md_path:
        md_path = Path(args.md_path)
        if not md_path.is_absolute():
            md_path = root / md_path
        md_path.parent.mkdir(parents=True, exist_ok=True)
        md_path.write_text(md_text, encoding="utf-8")
    print(md_text)
    verdict = "PASS" if result["ok"] else "FAIL"
    print(
        f"[suppression-ledger] {json_path} · {verdict} · "
        f"exit {0 if result['ok'] else 1}"
    )
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
