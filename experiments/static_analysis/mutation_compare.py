#!/usr/bin/env python3
"""정적 vs 동적(뮤테이션) 검출 비교 — 정적 분석 QA #5.

결정론적 뮤턴트 12종(Python)을 두고 두 검출 축을 따로 실측한다.

  ① 정적 축 : ruff(E,F,W,B,S,UP,I,ANN) · mypy --strict · bandit 이
               뮤턴트 파일 하나에서 무언가를 보고하는가.
  ② 동적 축 : 같은 뮤턴트를 보는 pytest 단위 테스트가 실패(킬)하는가.

두 축의 결과를 사분면으로 나눈다.

  · both         정적과 동적이 둘 다 잡음
  · static_only  정적만 잡음(동적 테스트는 그대로 통과)
  · dynamic_only 동적만 잡음(정적 도구는 조용함)
  · neither      둘 다 놓침 — 생존 뮤턴트(survivor)

뮤턴트마다 기대 사분면 · 기대 정적 규칙 ID · 기대 동적 결과(킬/생존)를 코드에
박아 두고, 실측이 하나라도 어긋나면 종료 코드 1 이다.

    python3 experiments/static_analysis/mutation_compare.py \\
        --json reports/static-analysis/mutation-compare.json \\
        --md reports/static-analysis/mutation-compare.md
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import sys
import time
from collections import Counter
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

# 사유: 단독 실행 때 루트를 sys.path에 넣은 뒤 게이트 도구를 불러온다.
from experiments.static_analysis import gate_static as GS  # noqa: E402

SAMPLE_DIR = HERE / "mutation_samples" / "python"
DEFAULT_JSON = ROOT / "reports" / "static-analysis" / "mutation-compare.json"
TOOLS: tuple[str, ...] = ("ruff", "mypy", "bandit")
QUADRANTS: tuple[str, ...] = ("both", "static_only", "dynamic_only", "neither")
SCHEMA_VERSION = 1


@dataclass(frozen=True)
class Mutant:
    """뮤턴트 하나의 표본과 기대값."""

    id: str
    title: str
    file: str
    test: str
    mutation: str
    quadrant: str
    expected_dynamic_killed: bool
    expected_static_rules: tuple[tuple[str, tuple[str, ...]], ...] = ()

    @property
    def static_expected(self) -> bool:
        """정적 도구가 잡아야 하는 뮤턴트인가(사분면 기준)."""
        return self.quadrant in ("both", "static_only")


# 정적만 5 · 동적만 4 · 둘 다 2 · 생존 1 = 12종.
# expected_static_rules 가 비어 있으면 세 도구 모두 0건이어야 한다(clean 계약).
MUTANTS: tuple[Mutant, ...] = (
    Mutant(
        "M01", "경계값 오프바이원",
        "m01_off_by_one.py", "test_m01_off_by_one.py",
        "range(len(values) - 1) — 마지막 원소를 합계에서 뺀다",
        "dynamic_only", True,
    ),
    Mutant(
        "M02", "부호 반전",
        "m02_sign_flip.py", "test_m02_sign_flip.py",
        "previous - current — 증가량의 부호를 뒤집는다",
        "dynamic_only", True,
    ),
    Mutant(
        "M03", "잘못된 상수",
        "m03_wrong_constant.py", "test_m03_wrong_constant.py",
        "RETRY_LIMIT 3 → 5 — 재시도 경계 상수를 바꾼다",
        "dynamic_only", True,
    ),
    Mutant(
        "M04", "미사용 지역 변수",
        "m04_unused_variable.py", "test_m04_unused_variable.py",
        "unused_scale = factor * 2 — 쓰지 않는 변수를 남긴다",
        "static_only", False,
        (("ruff", ("F841",)),),
    ),
    Mutant(
        "M05", "Iterable 인덱싱(타입 불일치)",
        "m05_iterable_index.py", "test_m05_iterable_index.py",
        "Iterable[int] 를 values[0] 으로 인덱싱한다",
        "static_only", False,
        (("mypy", ("index",)),),
    ),
    Mutant(
        "M06", "shell=True 명령 인젝션",
        "m06_shell_true.py", "test_m06_shell_true.py",
        "subprocess.run(f'echo {text}', shell=True) — 셸을 거친다",
        "static_only", False,
        (("ruff", ("S602",)), ("bandit", ("B602",))),
    ),
    Mutant(
        "M07", "eval 사용",
        "m07_eval_expr.py", "test_m07_eval_expr.py",
        "int(text) 대신 eval(text) 로 파싱한다",
        "static_only", False,
        (("ruff", ("S307",)), ("bandit", ("B307",))),
    ),
    Mutant(
        "M08", "None 가드 누락",
        "m08_none_guard.py", "test_m08_none_guard.py",
        "str | None 에 .strip() 을 그대로 호출한다",
        "both", True,
        (("mypy", ("union-attr",)),),
    ),
    Mutant(
        "M09", "0 나눗셈 가드 누락",
        "m09_zero_div_guard.py", "test_m09_zero_div_guard.py",
        "빈 목록 가드(if not values)를 지우고 len(values) 로 나눈다",
        "dynamic_only", True,
    ),
    Mutant(
        "M10", "SQL f-string 인젝션",
        "m10_sql_fstring.py", "test_m10_sql_fstring.py",
        "WHERE name = '{name}' — 사용자 값을 쿼리 문자열에 끼운다",
        "static_only", False,
        (("ruff", ("S608",)), ("bandit", ("B608",))),
    ),
    Mutant(
        "M11", "테스트 미커버 경계(생존)",
        "m11_untested_branch.py", "test_m11_untested_branch.py",
        "if price < 0 → if price <= 0 — 0 경계는 테스트가 닿지 않는다",
        "neither", False,
    ),
    Mutant(
        "M12", "타입 불일치 연산",
        "m12_type_mismatch.py", "test_m12_type_mismatch.py",
        "first + second → first + str(second) — int + str",
        "both", True,
        (("mypy", ("operator",)),),
    ),
)


def classify(static_hit: bool, dynamic_killed: bool) -> str:
    """두 축의 검출 여부를 4사분면 이름으로 바꾼다."""
    if static_hit and dynamic_killed:
        return "both"
    if static_hit:
        return "static_only"
    if dynamic_killed:
        return "dynamic_only"
    return "neither"


def scan_static(target: Path) -> dict[str, list[GS.Finding]]:
    """뮤턴트 파일 하나를 ruff · mypy --strict · bandit 으로 스캔한다."""
    return {
        "ruff": GS.scan_ruff(target),
        "mypy": GS.scan_mypy(target, strict=True),
        "bandit": GS.scan_bandit(target),
    }


def summarize_static(findings: dict[str, list[GS.Finding]]) -> dict[str, Any]:
    """도구별 Finding 목록을 요약하고 '정적 검출' 여부를 판정한다."""
    by_tool: dict[str, Any] = {}
    for tool in TOOLS:
        items = findings.get(tool, [])
        by_tool[tool] = {
            "total": len(items),
            "ids": sorted({item.rule for item in items}),
            "findings": [
                {"rule": item.rule, "line": item.line, "message": item.message}
                for item in items
            ],
        }
    hit = any(by_tool[tool]["total"] > 0 for tool in TOOLS)
    return {"hit": hit, "by_tool": by_tool}


def run_dynamic_test(test_path: Path, timeout: int = 120) -> dict[str, Any]:
    """뮤턴트의 pytest 테스트를 자식 프로세스로 돌려 킬/생존을 판정한다.

    pytest 종료 코드 0 = 테스트 통과(뮤턴트 생존), 1 = 테스트 실패(뮤턴트 킬).
    그 밖의 코드(2 수집 오류 · 4 사용 오류 · 5 수집 0건 등)는 킬로 세지 않고
    오류로 남긴다.
    """
    proc = GS._run(
        [
            sys.executable, "-m", "pytest", str(test_path),
            "-q", "-p", "no:cacheprovider",
        ],
        cwd=test_path.parent,
        timeout=timeout,
    )
    lines = (proc.stdout + proc.stderr).strip().splitlines()
    summary = lines[-1] if lines else ""
    if proc.returncode in (0, 1):
        return {
            "killed": proc.returncode == 1,
            "returncode": proc.returncode,
            "summary": summary,
            "error": None,
        }
    return {
        "killed": False,
        "returncode": proc.returncode,
        "summary": summary,
        "error": f"pytest exited {proc.returncode} (테스트 실패가 아닌 실행 오류)",
    }


def evaluate_mutant(
    mutant: Mutant,
    sample_dir: Path = SAMPLE_DIR,
    *,
    static_scanner: Callable[[Path], dict[str, list[GS.Finding]]] = scan_static,
    dynamic_runner: Callable[[Path], dict[str, Any]] = run_dynamic_test,
) -> dict[str, Any]:
    """뮤턴트 하나의 정적·동적 축을 실측하고 기대값과 대조한다."""
    path = sample_dir / mutant.file
    test_path = sample_dir / mutant.test
    static = summarize_static(static_scanner(path))
    dynamic = dynamic_runner(test_path)
    quadrant = classify(bool(static["hit"]), bool(dynamic["killed"]))

    missing_rules: dict[str, list[str]] = {}
    for tool, rules in mutant.expected_static_rules:
        detected = set(static["by_tool"][tool]["ids"])
        missing = [rule for rule in rules if rule not in detected]
        if missing:
            missing_rules[tool] = missing
    if mutant.expected_static_rules:
        static_ok = not missing_rules
    else:
        static_ok = not static["hit"]
    dynamic_ok = (
        bool(dynamic["killed"]) == mutant.expected_dynamic_killed
        and dynamic["error"] is None
    )
    quadrant_ok = quadrant == mutant.quadrant
    return {
        "id": mutant.id,
        "title": mutant.title,
        "file": mutant.file,
        "test": mutant.test,
        "mutation": mutant.mutation,
        "static": static,
        "dynamic": dynamic,
        "quadrant": quadrant,
        "expected_quadrant": mutant.quadrant,
        "expected_static_rules": {
            tool: list(rules) for tool, rules in mutant.expected_static_rules
        },
        "expected_dynamic_killed": mutant.expected_dynamic_killed,
        "missing_rules": missing_rules,
        "static_ok": static_ok,
        "dynamic_ok": dynamic_ok,
        "quadrant_ok": quadrant_ok,
        "ok": static_ok and dynamic_ok and quadrant_ok,
    }


def build_report(
    rows: Sequence[dict[str, Any]], generated_at: str, environment: dict[str, Any]
) -> dict[str, Any]:
    """뮤턴트별 실측 행을 4사분면 행렬과 함께 리포트 payload 로 묶는다."""
    matrix = Counter(str(row["quadrant"]) for row in rows)
    expected = Counter(str(row["expected_quadrant"]) for row in rows)
    return {
        "schema_version": SCHEMA_VERSION,
        "generated_at": generated_at,
        "environment": environment,
        "mutants": list(rows),
        "matrix": {q: matrix.get(q, 0) for q in QUADRANTS} | {"total": len(rows)},
        "expected_matrix": {
            q: expected.get(q, 0) for q in QUADRANTS
        } | {"total": len(rows)},
        "ok": all(bool(row["ok"]) for row in rows),
    }


def report_markdown(payload: dict[str, Any]) -> str:
    """CI Step Summary · 기록용 마크다운 요약."""
    verdict = "PASS" if payload["ok"] else "FAIL"
    matrix = payload["matrix"]
    env = payload.get("environment", {})
    tools = env.get("tools", {})
    lines = [f"### 정적 vs 동적(뮤테이션) 검출 비교 — {verdict}", ""]
    lines.append("| 사분면 | 정적만 | 동적만 | 둘 다 | 생존(둘 다 놓침) | 합계 |")
    lines.append("|---|---|---|---|---|---|")
    lines.append(
        f"| 뮤턴트 수 | {matrix['static_only']} | {matrix['dynamic_only']} "
        f"| {matrix['both']} | {matrix['neither']} | {matrix['total']} |"
    )
    lines.append("")
    lines.append("| ID | 뮤턴트 | 정적 검출 | 동적 | 사분면 | 판정 |")
    lines.append("|---|---|---|---|---|---|")
    for row in payload["mutants"]:
        static_ids = " · ".join(
            f"{tool} {'/'.join(info['ids'])}"
            for tool, info in row["static"]["by_tool"].items()
            if info["total"]
        ) or "—"
        dynamic_text = "킬" if row["dynamic"]["killed"] else "생존"
        lines.append(
            f"| {row['id']} | {row['title']} | {static_ids} | {dynamic_text} "
            f"| {row['quadrant']} | {'PASS' if row['ok'] else 'FAIL'} |"
        )
    lines.append("")
    lines.append(
        f"- 도구: {tools.get('ruff') or '없음'} · {tools.get('mypy') or '없음'} · "
        f"{tools.get('bandit') or '없음'} · {env.get('pytest') or 'pytest 없음'}"
    )
    lines.append(
        "- 동적 축은 뮤턴트별 pytest 단위 테스트 1파일(통과=생존 · 실패=킬)로 측정한다."
    )
    return "\n".join(lines) + "\n"


def collect_environment() -> dict[str, Any]:
    """실행 환경(도구 버전 · pytest 버전) 기록."""
    env = GS.collect_environment()
    proc = GS._run([sys.executable, "-m", "pytest", "--version"], timeout=60)
    first = proc.stdout.strip().splitlines()
    env["pytest"] = (
        first[0].strip() if proc.returncode == 0 and first else None
    )
    return env


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(
        description="정적 vs 동적(뮤테이션) 검출 비교 — 4사분면 행렬"
    )
    ap.add_argument(
        "--json", dest="json_path", default=str(DEFAULT_JSON),
        help="요약 JSON 출력 경로",
    )
    ap.add_argument("--md", dest="md_path", default="", help="마크다운 요약 경로(선택)")
    return ap


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    started = dt.datetime.now(dt.UTC)
    t0 = time.monotonic()
    environment = collect_environment()
    missing = [name for name in TOOLS if environment["tools"].get(name) is None]
    if missing:
        print(f"[mutation-compare] 도구 없음: {', '.join(missing)}", file=sys.stderr)
        return 2
    if environment.get("pytest") is None:
        print("[mutation-compare] pytest 없음", file=sys.stderr)
        return 2

    rows = [
        evaluate_mutant(
            mutant, SAMPLE_DIR,
            static_scanner=scan_static, dynamic_runner=run_dynamic_test,
        )
        for mutant in MUTANTS
    ]
    payload = build_report(
        rows, started.isoformat(timespec="seconds"), environment
    )
    payload["seconds"] = round(time.monotonic() - t0, 2)

    json_path = Path(args.json_path)
    if not json_path.is_absolute():
        json_path = ROOT / json_path
    json_path.parent.mkdir(parents=True, exist_ok=True)
    json_path.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True),
        encoding="utf-8",
    )
    md_text = report_markdown(payload)
    if args.md_path:
        md_path = Path(args.md_path)
        if not md_path.is_absolute():
            md_path = ROOT / md_path
        md_path.parent.mkdir(parents=True, exist_ok=True)
        md_path.write_text(md_text, encoding="utf-8")
    print(md_text)
    print(
        f"[mutation-compare] matrix {payload['matrix']} · "
        f"{json_path} · {payload['seconds']} s · exit {0 if payload['ok'] else 1}"
    )
    return 0 if payload["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
