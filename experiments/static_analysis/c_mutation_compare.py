#!/usr/bin/env python3
"""C 뮤턴트 쌍둥이 — 정적(cppcheck) vs 동적(컴파일·실행·sanitizer) 검출 비교.

정적 분석 QA #5 의 Python 뮤턴트 12종에 대응하는 C 표본 10종을 두고 두 검출 축을
따로 실측한다.

  ① 정적 축 : cppcheck(warning,style,performance,portability)가 뮤턴트 파일 하나에서
               무언가를 보고하는가.
  ② 동적 축 : 같은 파일의 main() 이 테스트 하네스다. 일반 빌드(gcc -O1)와
               sanitizer 빌드(-fsanitize=address,undefined 또는 -fsanitize=undefined)를
               컴파일·실행해, 종료 코드 0 이 아니면 킬(테스트 실패·시그널·sanitizer 보고),
               0 이면 생존으로 본다. 컴파일 실패·시간 초과는 킬이 아니라 오류다.

두 축의 결과를 사분면으로 나눈다.

  · both         정적과 동적이 둘 다 잡음
  · static_only  정적만 잡음(테스트는 통과)
  · dynamic_only 동적만 잡음(cppcheck 는 조용함)
  · neither      둘 다 놓침 — 생존 뮤턴트(survivor)

ASan 은 환경에 따라 런타임이 아예 뜨지 않을 수 있다(로컬 샌드박스처럼 그림자 메모리
예약이 막힌 경우). 그래서 address,undefined → undefined → 없음 순으로 프로브해
실제로 동작하는 sanitizer 를 고르고, 고른 모드를 리포트에 남긴다. LeakSanitizer 는
의도적으로 끈다(ASAN_OPTIONS=detect_leaks=0) — 누수 검출은 환경 차이가 커서 C08 메모리
누수 뮤턴트의 동적 결과가 로컬과 CI 에서 갈리지 않게 하려는 것이다.

    python3 experiments/static_analysis/c_mutation_compare.py \\
        --json reports/static-analysis/c-mutation-compare.json \\
        --md reports/static-analysis/c-mutation-compare.md
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import shutil
import subprocess
import sys
import tempfile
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

SAMPLE_DIR = HERE / "mutation_samples" / "c"
DEFAULT_JSON = ROOT / "reports" / "static-analysis" / "c-mutation-compare.json"
TOOLS: tuple[str, ...] = ("cppcheck",)
QUADRANTS: tuple[str, ...] = ("both", "static_only", "dynamic_only", "neither")
SCHEMA_VERSION = 1
# 프로브 순서 — 앞에서부터 실제로 컴파일·실행되는 첫 모드를 쓴다("" = sanitizer 없음).
SANITIZER_CANDIDATES: tuple[str, ...] = ("address,undefined", "undefined", "")
COMPILER_CANDIDATES: tuple[str, ...] = ("gcc", "cc", "clang")
COMPILE_TIMEOUT = 120
RUN_TIMEOUT = 30
# 실행 시 sanitizer 옵션 — 누수 검출(LSan)은 끄고 abort 는 켠다.
RUN_ENV_PREFIX: tuple[str, ...] = (
    "env",
    "ASAN_OPTIONS=detect_leaks=0:abort_on_error=1",
    "UBSAN_OPTIONS=print_stacktrace=1:halt_on_error=1",
)
PROBE_SOURCE = "int main(void) { return 0; }\n"


@dataclass(frozen=True)
class CMutant:
    """C 뮤턴트 하나의 표본과 기대값."""

    id: str
    title: str
    file: str
    mutation: str
    quadrant: str
    expected_dynamic_killed: bool
    expected_static_rules: tuple[str, ...] = ()

    @property
    def static_expected(self) -> bool:
        """정적 도구가 잡아야 하는 뮤턴트인가(사분면 기준)."""
        return self.quadrant in ("both", "static_only")


# 정적만 3 · 동적만 2 · 둘 다 4 · 생존 1 = 10종.
# expected_static_rules 가 비어 있으면 cppcheck 는 0건이어야 한다(clean 계약).
MUTANTS: tuple[CMutant, ...] = (
    CMutant(
        "C01", "오프바이원 루프 경계",
        "c01_off_by_one.c",
        "for (i = 0; i < count - 1; i++) — 마지막 원소를 합계에서 뺀다",
        "dynamic_only", True,
    ),
    CMutant(
        "C02", "부호 반전",
        "c02_sign_flip.c",
        "previous - current — 증가량의 부호를 뒤집는다",
        "dynamic_only", True,
    ),
    CMutant(
        "C03", "미사용 지역 변수",
        "c03_unused_variable.c",
        "int scale = factor * 2 — 쓰지 않는 변수를 남긴다",
        "static_only", False,
        ("unreadVariable",),
    ),
    CMutant(
        "C04", "NULL 가드 누락",
        "c04_null_deref.c",
        "enable=0 이면 NULL 포인터를 그대로 역참조한다",
        "both", True,
        ("nullPointer",),
    ),
    CMutant(
        "C05", "배열 경계 초과",
        "c05_array_oob.c",
        "slots[4] 를 i <= 4 로 돌며 인덱스 4를 읽는다",
        "both", True,
        ("arrayIndexOutOfBounds",),
    ),
    CMutant(
        "C06", "이중 해제",
        "c06_double_free.c",
        "free(q) 뒤에 free(q) 를 한 번 더 호출한다",
        "both", True,
        ("doubleFree",),
    ),
    CMutant(
        "C07", "0 나눗셈 가드 누락",
        "c07_zero_div.c",
        "divisor == 0 분기 안에서 100 / divisor 를 그대로 계산한다",
        "both", True,
        ("zerodivcond",),
    ),
    CMutant(
        "C08", "메모리 누수",
        "c08_memory_leak.c",
        "malloc 한 buf 를 해제하지 않고 반환한다",
        "static_only", False,
        ("memleak",),
    ),
    CMutant(
        "C09", "미초기화 변수",
        "c09_uninit_var.c",
        "enable=0 이면 gain 이 초기화되지 않은 채 반환된다",
        "static_only", False,
        ("uninitvar",),
    ),
    CMutant(
        "C10", "미커버 경계(생존)",
        "c10_untested_boundary.c",
        "price < 0 → price <= 0 — 0 경계는 테스트가 닿지 않는다",
        "neither", False,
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


# ── 컴파일러 · sanitizer 선택 ────────────────────────────────────────────────

def resolve_compiler() -> list[str] | None:
    """C 컴파일러 명령을 찾는다(환경 변수 CC 우선, 다음 gcc·cc·clang)."""
    cc_env = os.environ.get("CC", "").strip()
    if cc_env:
        first = cc_env.split()[0]
        if shutil.which(first) is not None:
            return cc_env.split()
    for name in COMPILER_CANDIDATES:
        found = shutil.which(name)
        if found is not None:
            return [found]
    return None


def compiler_version(compiler: Sequence[str]) -> str | None:
    """컴파일러 버전 문자열(첫 줄). 없으면 None."""
    try:
        proc = GS._run([*compiler, "--version"], timeout=60)
    except (OSError, subprocess.TimeoutExpired):
        return None
    first = proc.stdout.strip().splitlines()
    if proc.returncode == 0 and first:
        return first[0].strip()
    return None


def sanitizer_flags(mode: str) -> list[str]:
    """sanitizer 모드 문자열을 gcc 플래그로 바꾼다("" 는 빈 목록)."""
    parts = [part for part in mode.split(",") if part]
    if not parts:
        return []
    return [
        f"-fsanitize={','.join(parts)}",
        "-fno-sanitize-recover=all",
        "-fno-omit-frame-pointer",
    ]


def _compile(
    compiler: Sequence[str], source: Path, binary: Path, mode: str
) -> dict[str, Any]:
    """소스 하나를 컴파일한다(성공 여부와 오류 꼬리를 돌려준다)."""
    cmd = [
        *compiler, "-std=c11", "-g", "-O1", *sanitizer_flags(mode),
        str(source), "-o", str(binary),
    ]
    try:
        proc = GS._run(cmd, cwd=source.parent, timeout=COMPILE_TIMEOUT)
    except subprocess.TimeoutExpired:
        return {"compiled": False, "returncode": None,
                "stderr_tail": "compile timeout"}
    if proc.returncode != 0 or not binary.exists():
        tail = (proc.stderr or proc.stdout or "").strip()[-400:]
        return {"compiled": False, "returncode": proc.returncode,
                "stderr_tail": tail}
    return {"compiled": True, "returncode": 0, "stderr_tail": ""}


def _run_binary(binary: Path, cwd: Path) -> dict[str, Any]:
    """컴파일한 실행 파일을 돌려 종료 코드를 읽는다(비정상 신호도 여기서 읽는다)."""
    cmd = [*RUN_ENV_PREFIX, str(binary)]
    try:
        proc = GS._run(cmd, cwd=cwd, timeout=RUN_TIMEOUT)
    except subprocess.TimeoutExpired:
        return {
            "ran": True, "exit_code": None, "signal": None, "killed": False,
            "stdout_tail": "", "stderr_tail": "run timeout",
            "error": "run timeout (테스트 실패가 아닌 실행 오류)",
        }
    code = proc.returncode
    return {
        "ran": True,
        "exit_code": code,
        "signal": -code if code < 0 else None,
        "killed": code != 0,
        "stdout_tail": (proc.stdout or "").strip()[-200:],
        "stderr_tail": (proc.stderr or "").strip()[-300:],
        "error": None,
    }


def compile_and_run(
    source: Path, workdir: Path, *, compiler: Sequence[str], mode: str
) -> dict[str, Any]:
    """한 variant(plain 또는 sanitizer)로 컴파일하고 실행한다."""
    slug = mode.replace(",", "_") or "plain"
    binary = workdir / f"{source.stem}_{slug}.out"
    build = _compile(compiler, source, binary, mode)
    if not build["compiled"]:
        return {
            "mode": mode or "plain",
            "compiled": False,
            "ran": False,
            "exit_code": None,
            "signal": None,
            "killed": False,
            "stdout_tail": "",
            "stderr_tail": build.get("stderr_tail", ""),
            "error": f"compile failed ({build.get('returncode')})",
        }
    result = _run_binary(binary, workdir)
    result["mode"] = mode or "plain"
    result["compiled"] = True
    return result


def run_dynamic_c(
    source: Path,
    *,
    workdir: Path,
    compiler: Sequence[str],
    sanitizer_mode: str,
) -> dict[str, Any]:
    """뮤턴트 하나를 plain 빌드와 sanitizer 빌드로 각각 실행해 킬/생존을 판정한다."""
    runs = [compile_and_run(source, workdir, compiler=compiler, mode="")]
    if sanitizer_mode:
        runs.append(
            compile_and_run(
                source, workdir, compiler=compiler, mode=sanitizer_mode
            )
        )
    errors = [r["error"] for r in runs if r.get("error")]
    killed = any(bool(r.get("killed")) for r in runs)
    plain = runs[0]
    sanitized = runs[1] if len(runs) > 1 else None
    return {
        "killed": killed,
        "sanitizer_mode": sanitizer_mode or "none",
        "runs": runs,
        "plain": plain,
        "sanitized": sanitized,
        "error": errors[0] if errors else None,
    }


def select_sanitizer(
    compiler: Sequence[str],
    workdir: Path,
    *,
    candidates: Sequence[str] = SANITIZER_CANDIDATES,
    probe: Callable[[str], bool] | None = None,
) -> dict[str, Any]:
    """실제로 컴파일·실행되는 첫 sanitizer 모드를 고른다("" = sanitizer 없음)."""
    attempts: list[dict[str, Any]] = []

    def default_probe(mode: str) -> bool:
        source = workdir / "sanitizer_probe.c"
        source.write_text(PROBE_SOURCE, encoding="utf-8")
        run = compile_and_run(
            source, workdir, compiler=compiler, mode=mode
        )
        return bool(run["compiled"] and run["error"] is None and run["killed"] is False)

    chosen_probe = probe or default_probe
    selected = ""
    for mode in candidates:
        ok = False
        if mode == "":
            ok = True
        else:
            try:
                ok = bool(chosen_probe(mode))
            except (OSError, RuntimeError):
                ok = False
        attempts.append({"mode": mode or "none", "ok": ok})
        if ok:
            selected = mode
            break
    return {"mode": selected, "attempts": attempts}


# ── 평가 · 리포트 ────────────────────────────────────────────────────────────

def scan_static(target: Path) -> list[GS.Finding]:
    """C 뮤턴트 파일 하나를 cppcheck 로 스캔한다."""
    return GS.scan_cppcheck(target)


def summarize_static(findings: Sequence[GS.Finding]) -> dict[str, Any]:
    """cppcheck Finding 목록을 요약하고 '정적 검출' 여부를 판정한다."""
    ids = sorted({item.rule for item in findings})
    return {
        "hit": len(findings) > 0,
        "total": len(findings),
        "ids": ids,
        "findings": [
            {"rule": item.rule, "line": item.line, "message": item.message}
            for item in findings
        ],
    }


def evaluate_mutant(
    mutant: CMutant,
    sample_dir: Path = SAMPLE_DIR,
    *,
    static_scanner: Callable[[Path], list[GS.Finding]] = scan_static,
    dynamic_runner: Callable[[Path], dict[str, Any]],
) -> dict[str, Any]:
    """뮤턴트 하나의 정적·동적 축을 실측하고 기대값과 대조한다."""
    path = sample_dir / mutant.file
    static = summarize_static(static_scanner(path))
    dynamic = dynamic_runner(path)
    quadrant = classify(bool(static["hit"]), bool(dynamic["killed"]))

    detected = set(static["ids"])
    missing = [rule for rule in mutant.expected_static_rules if rule not in detected]
    if mutant.expected_static_rules:
        static_ok = not missing
    else:
        static_ok = not static["hit"]
    dynamic_ok = (
        bool(dynamic["killed"]) == mutant.expected_dynamic_killed
        and dynamic.get("error") is None
    )
    quadrant_ok = quadrant == mutant.quadrant
    return {
        "id": mutant.id,
        "title": mutant.title,
        "file": mutant.file,
        "mutation": mutant.mutation,
        "static": static,
        "dynamic": dynamic,
        "quadrant": quadrant,
        "expected_quadrant": mutant.quadrant,
        "expected_static_rules": list(mutant.expected_static_rules),
        "expected_dynamic_killed": mutant.expected_dynamic_killed,
        "missing_rules": missing,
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
    lines = [f"### C 뮤턴트 쌍둥이 — 정적(cppcheck) vs 동적(컴파일·실행) — {verdict}", ""]
    lines.append("| 사분면 | 정적만 | 동적만 | 둘 다 | 생존(둘 다 놓침) | 합계 |")
    lines.append("|---|---|---|---|---|---|")
    lines.append(
        f"| 뮤턴트 수 | {matrix['static_only']} | {matrix['dynamic_only']} "
        f"| {matrix['both']} | {matrix['neither']} | {matrix['total']} |"
    )
    lines.append("")
    lines.append("| ID | 뮤턴트 | cppcheck | 동적(일반/산화) | 사분면 | 판정 |")
    lines.append("|---|---|---|---|---|---|")
    for row in payload["mutants"]:
        static_ids = " · ".join(row["static"]["ids"]) or "—"
        plain = row["dynamic"]["plain"]
        sanitized = row["dynamic"].get("sanitized")
        plain_text = "킬" if plain.get("killed") else "생존"
        if sanitized is not None:
            san_text = "킬" if sanitized.get("killed") else "생존"
            dynamic_text = f"{plain_text}/{san_text}"
        else:
            dynamic_text = plain_text
        lines.append(
            f"| {row['id']} | {row['title']} | {static_ids} | {dynamic_text} "
            f"| {row['quadrant']} | {'PASS' if row['ok'] else 'FAIL'} |"
        )
    lines.append("")
    lines.append(
        f"- 도구: {tools.get('cppcheck') or '없음'} · 컴파일러: "
        f"{env.get('compiler') or '없음'} · sanitizer: {env.get('sanitizer') or 'none'}"
    )
    lines.append(
        "- 동적 축: 뮤턴트 파일의 main() 테스트 하네스를 일반 빌드와 sanitizer 빌드로 "
        "컴파일·실행해 종료 코드 0 이 아니면 킬(실패·시그널·sanitizer 보고)로 본다. "
        "LeakSanitizer 는 끈다(ASAN_OPTIONS=detect_leaks=0)."
    )
    return "\n".join(lines) + "\n"


def collect_environment(compiler: Sequence[str] | None = None) -> dict[str, Any]:
    """실행 환경(도구 버전 · 컴파일러 버전) 기록."""
    env = GS.collect_environment()
    chosen = compiler if compiler is not None else resolve_compiler()
    env["compiler"] = compiler_version(chosen) if chosen is not None else None
    return env


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(
        description="C 뮤턴트 쌍둥이 — 정적(cppcheck) vs 동적(컴파일·실행) 4사분면"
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
    compiler = resolve_compiler()
    environment = collect_environment(compiler)
    missing = [name for name in TOOLS if environment["tools"].get(name) is None]
    if missing:
        print(f"[c-mutation-compare] 도구 없음: {', '.join(missing)}", file=sys.stderr)
        return 2
    if compiler is None:
        print("[c-mutation-compare] C 컴파일러 없음(gcc/cc/clang)", file=sys.stderr)
        return 2

    with tempfile.TemporaryDirectory(prefix="c-mutation-") as tmp:
        workdir = Path(tmp)
        selection = select_sanitizer(compiler, workdir)
        mode = str(selection["mode"])
        environment["sanitizer"] = mode or "none"
        environment["sanitizer_attempts"] = selection["attempts"]

        def dynamic_runner(path: Path) -> dict[str, Any]:
            return run_dynamic_c(
                path, workdir=workdir, compiler=compiler, sanitizer_mode=mode
            )

        rows = [
            evaluate_mutant(
                mutant, SAMPLE_DIR,
                static_scanner=scan_static, dynamic_runner=dynamic_runner,
            )
            for mutant in MUTANTS
        ]
    payload = build_report(rows, started.isoformat(timespec="seconds"), environment)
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
        f"[c-mutation-compare] matrix {payload['matrix']} · sanitizer="
        f"{environment['sanitizer']} · {json_path} · {payload['seconds']} s · "
        f"exit {0 if payload['ok'] else 1}"
    )
    return 0 if payload["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
