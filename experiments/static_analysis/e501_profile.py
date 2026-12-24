#!/usr/bin/env python3
"""E501 장문 라인(88자 초과) 분포·패턴 분석 리포트 — 정적 분석 QA #9.

`style` 버킷의 대부분(4,130건, 2026-12-24 QA #12 기준)을 차지하는 ruff ``E501`` 을 폴더와 패턴으로
정량 분류한다. 단순 건수만 세지 않고, 줄마다 "무엇 때문에 길었는지"(주석·독스트링·
문자열·f-string·assert·호출/리터럴·import·URL·억제 주석 …)를 토크나이저로 판별해
정리 난이도 3단계로 나눈다.

  · ``wrap``  — 줄바꿈만 하면 해소: import · assert · 호출/리터럴 · 시그니처
  · ``text``  — 주석·문자열·독스트링·f-string: 손으로 줄을 나누거나 문장을 다듬는다
  · ``leave`` — URL · 억제 주석 등 그대로 두는 편이 나은 줄

이 리포트는 **정보성(비차단)** 이다. 판정(종료 코드)은 항상 0 이고 코드를 고치지 않는다.

    python3 experiments/static_analysis/e501_profile.py \\\\
        --json reports/static-analysis/e501-profile.json \\\\
        --md reports/static-analysis/e501-profile.md
"""

from __future__ import annotations

import argparse
import datetime as dt
import io
import json
import re
import subprocess  # nosec B404 - 사유: ruff CLI 를 자식 프로세스로 실행한다.
import sys
import tokenize
from collections import Counter, defaultdict
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]

DEFAULT_JSON = ROOT / "reports" / "static-analysis" / "e501-profile.json"
DEFAULT_MD = ROOT / "reports" / "static-analysis" / "e501-profile.md"
DEFAULT_EXCLUDES: tuple[str, ...] = ("experiments/static_analysis",)
KST = dt.timezone(dt.timedelta(hours=9))
SCHEMA_VERSION = 1
DEFAULT_TOP_FILES = 10

_WIDTH_RE = re.compile(r"\((\d+) > (\d+)\)")
_DIRECTIVE_RE = re.compile(
    r"^#\s*(?:noqa|nosec|type:\s*ignore|pylint:|pragma)\b", re.IGNORECASE
)
_LENGTH_BUCKETS: tuple[tuple[str, int, int], ...] = (
    ("89-100", 89, 100),
    ("101-110", 101, 110),
    ("111-120", 111, 120),
    ("121-150", 121, 150),
    ("151+", 151, 10**9),
)

# 패턴 → 정리 난이도 tier
KIND_TIER: dict[str, str] = {
    "import": "wrap",
    "assert": "wrap",
    "call": "wrap",
    "signature": "wrap",
    "comment": "text",
    "docstring": "text",
    "string": "text",
    "fstring": "text",
    "url": "leave",
    "directive": "leave",
    "other": "leave",
}
TIER_ORDER: tuple[str, ...] = ("wrap", "text", "leave")
TIER_LABELS: dict[str, str] = {
    "wrap": "줄바꿈 후보",
    "text": "주석·문자열 정리",
    "leave": "그대로 두기",
}
KIND_LABELS: dict[str, str] = {
    "import": "import",
    "assert": "assert",
    "call": "호출·리터럴",
    "signature": "시그니처",
    "comment": "주석",
    "docstring": "독스트링",
    "string": "문자열",
    "fstring": "f-string",
    "url": "URL",
    "directive": "억제 주석",
    "other": "기타",
}
KIND_ORDER: tuple[str, ...] = tuple(KIND_TIER)


@dataclass(frozen=True)
class E501Finding:
    """ruff E501 지적 하나 — 파일(리포 상대 경로) · 1-based 행 · 실제 폭."""

    file: str
    line: int
    width: int


@dataclass
class TokenIndex:
    """한 파일의 토큰 요약 — 주석 시작 열 · 독스트링 · f-string · 여러 줄 문자열 행."""

    comment_cols: dict[int, int]
    docstring_rows: set[int]
    fstring_rows: set[int]
    multiline_string_rows: set[int]


def folder_of(path: str) -> str:
    """``experiments/wireless/day25/x.py`` → ``experiments/wireless``."""
    parts = Path(path).parts
    if len(parts) >= 3:
        return "/".join(parts[:2])
    if len(parts) == 2:
        return parts[0]
    return "."


def scope_of(path: str) -> str:
    return "tests" if path.startswith("tests/") else "source"


def _relpath(filename: str, root: Path) -> str:
    try:
        return Path(filename).resolve().relative_to(root.resolve()).as_posix()
    except ValueError:
        return filename.replace("\\", "/")


def parse_ruff_json(text: str, root: Path) -> list[E501Finding]:
    """ruff ``--output-format json`` 출력에서 E501 만 꺼낸다."""
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        return []
    if not isinstance(data, list):
        return []
    out: list[E501Finding] = []
    for item in data:
        if not isinstance(item, dict) or item.get("code") != "E501":
            continue
        loc = item.get("location")
        filename = item.get("filename")
        message = item.get("message")
        if not isinstance(loc, dict) or not isinstance(filename, str):
            continue
        row = loc.get("row")
        if not isinstance(row, int):
            continue
        width = 0
        if isinstance(message, str):
            m = _WIDTH_RE.search(message)
            if m:
                width = int(m.group(1))
        out.append(E501Finding(_relpath(filename, root), row, width))
    return out


def token_index(source: str) -> TokenIndex:
    """파일 원문을 토큰으로 훑어 주석·독스트링·f-string·여러 줄 문자열 행을 모은다."""
    comment_cols: dict[int, int] = {}
    docstring_rows: set[int] = set()
    fstring_rows: set[int] = set()
    multiline_string_rows: set[int] = set()
    try:
        toks = list(tokenize.generate_tokens(io.StringIO(source).readline))
    except (tokenize.TokenError, IndentationError, SyntaxError):
        return TokenIndex(comment_cols, docstring_rows, fstring_rows, multiline_string_rows)

    trivial = {
        tokenize.NL, tokenize.INDENT, tokenize.DEDENT,
        tokenize.COMMENT, tokenize.ENCODING,
    }
    fstring_start = getattr(tokenize, "FSTRING_START", None)
    fstring_end = getattr(tokenize, "FSTRING_END", None)
    f_stack: list[int] = []
    for tok in toks:
        if tok.type == tokenize.COMMENT:
            comment_cols[tok.start[0]] = tok.start[1]
        elif tok.type == tokenize.STRING and tok.end[0] > tok.start[0]:
            for row in range(tok.start[0] + 1, tok.end[0] + 1):
                multiline_string_rows.add(row)
        elif fstring_start is not None and tok.type == fstring_start:
            f_stack.append(tok.start[0])
        elif fstring_end is not None and tok.type == fstring_end and f_stack:
            first = f_stack.pop()
            for row in range(first, tok.end[0] + 1):
                fstring_rows.add(row)

    # 독스트링: 문장이 STRING 토큰(연결 포함)만으로 이루어진 경우(모듈·클래스·함수 첫 문장)
    sig_idx = [i for i, t in enumerate(toks) if t.type not in trivial]
    for pos, i in enumerate(sig_idx):
        tok = toks[i]
        if tok.type != tokenize.STRING:
            continue
        prev_type = toks[sig_idx[pos - 1]].type if pos > 0 else tokenize.ENDMARKER
        if prev_type not in (tokenize.NEWLINE, tokenize.ENDMARKER):
            continue
        chain = [tok]
        j = pos + 1
        while j < len(sig_idx) and toks[sig_idx[j]].type == tokenize.STRING:
            chain.append(toks[sig_idx[j]])
            j += 1
        after = toks[sig_idx[j]].type if j < len(sig_idx) else tokenize.ENDMARKER
        if after in (tokenize.NEWLINE, tokenize.ENDMARKER):
            for st in chain:
                for row in range(st.start[0], st.end[0] + 1):
                    docstring_rows.add(row)
    return TokenIndex(comment_cols, docstring_rows, fstring_rows, multiline_string_rows)


def classify(line: str, row: int, idx: TokenIndex) -> str:
    """E501 한 줄을 패턴 하나로 분류한다(우선순위 순)."""
    clean = line.rstrip("\r\n")
    ccol = idx.comment_cols.get(row)
    code = clean[:ccol].rstrip() if ccol is not None else clean.rstrip()
    code_s = code.strip()
    if ccol is not None and _DIRECTIVE_RE.match(clean[ccol:]):
        return "directive"
    if not code_s:
        return "comment"
    if row in idx.docstring_rows:
        return "docstring"
    if "http://" in code_s or "https://" in code_s:
        return "url"
    if code_s.startswith(("import ", "from ")):
        return "import"
    if code_s.startswith("assert "):
        return "assert"
    if code_s.startswith(("def ", "class ", "async def ", "@")):
        return "signature"
    if row in idx.fstring_rows:
        return "fstring"
    if row in idx.multiline_string_rows:
        return "string"
    if code_s[0] in "\"'":
        return "string" if not any(ch in code_s for ch in "([{") else "call"
    if any(ch in code_s for ch in "([{"):
        return "call"
    if "," in code_s:
        return "call"
    return "other"


def _share(count: int, total: int) -> float:
    if total <= 0:
        return 0.0
    return round(count / total, 4)


def _percentile(values: Sequence[int], q: float) -> int:
    if not values:
        return 0
    ordered = sorted(values)
    pos = min(len(ordered) - 1, max(0, int(round(q * (len(ordered) - 1)))))
    return ordered[pos]


def build_report(
    findings: Sequence[E501Finding],
    *,
    kinds: dict[E501Finding, str],
    generated_on: str,
    top_files: int = DEFAULT_TOP_FILES,
    wide_only: int = 0,
) -> dict[str, Any]:
    """E501 지적 목록 + 분류 결과를 폴더·패턴·난이도로 접은 리포트 payload."""
    total = len(findings)
    kind_counts: Counter[str] = Counter()
    tier_counts: Counter[str] = Counter()
    folder_counts: Counter[str] = Counter()
    folder_kinds: dict[str, Counter[str]] = defaultdict(Counter)
    folder_files: dict[str, set[str]] = defaultdict(set)
    file_counts: Counter[str] = Counter()
    file_kinds: dict[str, Counter[str]] = defaultdict(Counter)
    scope_counts: Counter[str] = Counter()
    widths: list[int] = []
    for f in findings:
        kind = kinds.get(f, "other")
        tier = KIND_TIER.get(kind, "leave")
        folder = folder_of(f.file)
        kind_counts[kind] += 1
        tier_counts[tier] += 1
        folder_counts[folder] += 1
        folder_kinds[folder][kind] += 1
        folder_files[folder].add(f.file)
        file_counts[f.file] += 1
        file_kinds[f.file][kind] += 1
        scope_counts[scope_of(f.file)] += 1
        widths.append(f.width)

    length_buckets: dict[str, int] = {}
    for name, lo, hi in _LENGTH_BUCKETS:
        length_buckets[name] = sum(1 for w in widths if lo <= w <= hi)

    by_folder: list[dict[str, Any]] = []
    for folder, count in sorted(folder_counts.items(), key=lambda kv: (-kv[1], kv[0])):
        kc = folder_kinds[folder]
        tier_row = {
            tier: sum(n for k, n in kc.items() if KIND_TIER.get(k) == tier)
            for tier in TIER_ORDER
        }
        by_folder.append({
            "folder": folder,
            "count": count,
            "files": len(folder_files[folder]),
            "share": _share(count, total),
            "by_kind": dict(sorted(kc.items(), key=lambda kv: (-kv[1], kv[0]))),
            "by_tier": tier_row,
            "wrap_share": _share(tier_row["wrap"], count),
            "top_kind": sorted(kc.items(), key=lambda kv: (-kv[1], kv[0]))[0][0],
        })

    roadmap: list[dict[str, Any]] = []
    ranked = sorted(
        by_folder,
        key=lambda r: (-r["by_tier"]["wrap"], -r["count"], r["folder"]),
    )
    for rank, row in enumerate(ranked, start=1):
        wrap = row["by_tier"]["wrap"]
        if row["wrap_share"] >= 0.5:
            note = "줄바꿈 후보가 절반 이상 — 1순위 정리 대상"
        elif wrap >= 20:
            note = "줄바꿈 후보가 많아 묶음 정리 후보"
        else:
            note = "주석·문자열 비중 높음 — 손으로 다듬을 때 함께 정리"
        roadmap.append({
            "rank": rank,
            "folder": row["folder"],
            "count": row["count"],
            "wrap": wrap,
            "text": row["by_tier"]["text"],
            "leave": row["by_tier"]["leave"],
            "wrap_share": row["wrap_share"],
            "note": note,
        })

    top = [
        {
            "file": file,
            "count": count,
            "by_kind": dict(sorted(file_kinds[file].items(), key=lambda kv: (-kv[1], kv[0]))),
        }
        for file, count in sorted(file_counts.items(), key=lambda kv: (-kv[1], kv[0]))[:top_files]
    ]

    return {
        "schema_version": SCHEMA_VERSION,
        "generated_on": generated_on,
        "informational": True,
        "rule": "E501",
        "threshold": 88,
        "total": total,
        "files": len(file_counts),
        "folders": len(folder_counts),
        "by_scope": dict(sorted(scope_counts.items())),
        "by_tier": {tier: int(tier_counts.get(tier, 0)) for tier in TIER_ORDER},
        "by_kind": [
            {"kind": kind, "label": KIND_LABELS[kind], "tier": KIND_TIER[kind],
             "count": int(kind_counts.get(kind, 0)),
             "share": _share(int(kind_counts.get(kind, 0)), total)}
            for kind in KIND_ORDER
        ],
        "length": {
            "min": min(widths) if widths else 0,
            "median": _percentile(widths, 0.5),
            "p90": _percentile(widths, 0.9),
            "max": max(widths) if widths else 0,
            "buckets": length_buckets,
            "wide_only": wide_only,
            "wide_only_share": _share(wide_only, total),
        },
        "by_folder": by_folder,
        "roadmap": roadmap,
        "top_files": top,
        "top_files_total": len(file_counts),
    }


def _pct(share: float) -> str:
    return f"{share * 100:.1f}%"


def _fmt_counts(counts: dict[str, int]) -> str:
    if not counts:
        return "-"
    return " · ".join(f"{KIND_LABELS.get(k, k)} {v}" for k, v in counts.items())


def report_markdown(payload: dict[str, Any]) -> str:
    """CI Step Summary·기록용 마크다운 요약."""
    lines = ["### E501 장문 라인 분포 분석 (정보성 · 비차단)", ""]
    length = payload["length"]
    lines.append("| 항목 | 값 |")
    lines.append("|---|---|")
    lines.append(
        f"| E501 | {payload['total']}건 · {payload['files']}파일 · "
        f"{payload['folders']}폴더 (기준 88자) |"
    )
    lines.append(
        f"| 폭 | 최소 {length['min']} · 중앙 {length['median']} · "
        f"p90 {length['p90']} · 최대 {length['max']} |"
    )
    lines.append(
        f"| 한글 폭 때문만 | {length.get('wide_only', 0)}건 "
        f"({_pct(length.get('wide_only_share', 0.0))}, 글자 수는 88 이하인데 "
        "전각 폭 때문에 넘는 줄) |"
    )
    tier_text = " · ".join(
        f"{TIER_LABELS[t]} {payload['by_tier'][t]}"
        for t in TIER_ORDER if payload["by_tier"].get(t)
    )
    lines.append(f"| 정리 난이도 | {tier_text} |")
    lines.append("")
    lines.append("| 폴더 | 건수 | 파일 | 비중 | 줄바꿈 후보 | 주석·문자열 | 그대로 | 주요 패턴 |")
    lines.append("|---|---|---|---|---|---|---|---|")
    for row in payload["by_folder"]:
        t = row["by_tier"]
        lines.append(
            f"| {row['folder']} | {row['count']} | {row['files']} | {_pct(row['share'])} "
            f"| {t['wrap']} | {t['text']} | {t['leave']} "
            f"| {KIND_LABELS.get(row['top_kind'], row['top_kind'])} |"
        )
    lines.append("")
    lines.append("| 순위 | 폴더 | 건수 | 줄바꿈 후보 | 비중 | 메모 |")
    lines.append("|---|---|---|---|---|---|")
    for item in payload["roadmap"]:
        lines.append(
            f"| {item['rank']} | {item['folder']} | {item['count']} "
            f"| {item['wrap']} | {_pct(item['wrap_share'])} | {item['note']} |"
        )
    lines.append("")
    lines.append("| 패턴 | 난이도 | 건수 | 비중 |")
    lines.append("|---|---|---|---|")
    for row in payload["by_kind"]:
        if row["count"]:
            lines.append(
                f"| {row['label']} | {TIER_LABELS[row['tier']]} | {row['count']} "
                f"| {_pct(row['share'])} |"
            )
    lines.append("")
    lines.append(
        "- 줄바꿈 후보(`wrap`)는 import·assert·호출/리터럴·시그니처처럼 괄호로 감싸 "
        "줄만 나누면 88자 아래로 내려가는 줄이다. `text` 는 주석·독스트링·문자열이라 "
        "문장을 다듬거나 문자열을 분할해야 한다."
    )
    lines.append(
        "- 이 리포트는 비차단 정보성이며 코드를 고치지 않는다. 실제 정리는 폴더 순위대로 "
        "작은 배치로 나눠 하고, 각 배치 뒤 래칫·버킷 게이트로 확인한다."
    )
    return "\n".join(lines) + "\n"


def run_ruff(root: Path, excludes: Sequence[str]) -> str:
    """저장소 전체에 ruff ``--select E501`` 을 돌려 JSON 문자열을 돌려준다."""
    cmd = ["ruff", "check", "--no-cache", "--select", "E501", "--output-format", "json"]
    for path in excludes:
        cmd.extend(["--exclude", path])
    cmd.append(".")
    proc = subprocess.run(  # nosec B603 - 사유: 고정 인자로 ruff CLI 만 실행한다.
        cmd, cwd=root, capture_output=True, text=True, check=False
    )
    return proc.stdout


def collect(
    root: Path,
    *,
    excludes: Sequence[str] = DEFAULT_EXCLUDES,
    ruff_json: str | None = None,
) -> tuple[list[E501Finding], dict[E501Finding, str], int]:
    """E501 지적을 모으고 줄마다 패턴을 분류한다(전각 폭 때문에만 넘는 줄 수도 센다)."""
    raw = Path(ruff_json).read_text(encoding="utf-8") if ruff_json else run_ruff(root, excludes)
    findings = parse_ruff_json(raw, root)
    sources: dict[str, list[str]] = {}
    indexes: dict[str, TokenIndex] = {}
    kinds: dict[E501Finding, str] = {}
    wide_only = 0
    for f in findings:
        if f.file not in sources:
            path = root / f.file
            try:
                text = path.read_text(encoding="utf-8", errors="replace")
            except OSError:
                text = ""
            sources[f.file] = text.splitlines()
            indexes[f.file] = token_index(text)
        lines = sources[f.file]
        line = lines[f.line - 1] if 1 <= f.line <= len(lines) else ""
        kinds[f] = classify(line, f.line, indexes[f.file])
        if len(line) <= 88 < f.width:
            wide_only += 1
    return findings, kinds, wide_only


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="E501 장문 라인 분포·패턴 분석 리포트 (정보성 · 비차단)"
    )
    parser.add_argument("--root", default=str(ROOT), help="저장소 루트")
    parser.add_argument("--json", dest="json_path", default=str(DEFAULT_JSON))
    parser.add_argument("--md", dest="md_path", default="")
    parser.add_argument(
        "--ruff-json", default=None,
        help="미리 받아 둔 ruff E501 JSON 파일(생략하면 ruff 를 직접 실행)",
    )
    parser.add_argument(
        "--exclude", action="append", default=None,
        help=f"ruff 제외 경로(기본: {', '.join(DEFAULT_EXCLUDES)})",
    )
    parser.add_argument("--top", type=int, default=DEFAULT_TOP_FILES)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    root = Path(args.root).resolve()
    excludes = tuple(args.exclude) if args.exclude else DEFAULT_EXCLUDES
    findings, kinds, wide_only = collect(root, excludes=excludes, ruff_json=args.ruff_json)
    generated_on = dt.datetime.now(KST).isoformat(timespec="seconds")
    payload = build_report(
        findings, kinds=kinds, generated_on=generated_on, top_files=args.top,
        wide_only=wide_only,
    )

    json_path = Path(args.json_path)
    if not json_path.is_absolute():
        json_path = root / json_path
    try:
        json_path.parent.mkdir(parents=True, exist_ok=True)
        json_path.write_text(
            json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True),
            encoding="utf-8",
        )
        if args.md_path:
            md_path = Path(args.md_path)
            if not md_path.is_absolute():
                md_path = root / md_path
            md_path.parent.mkdir(parents=True, exist_ok=True)
            md_path.write_text(report_markdown(payload), encoding="utf-8")
    except OSError as exc:
        print(f"[e501-profile] 쓰기 실패: {exc}", file=sys.stderr)
        return 2
    print(
        f"[e501-profile] {payload['total']}건 · {payload['files']}파일 · "
        f"wrap {payload['by_tier']['wrap']} / text {payload['by_tier']['text']} / "
        f"leave {payload['by_tier']['leave']} -> {json_path}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
