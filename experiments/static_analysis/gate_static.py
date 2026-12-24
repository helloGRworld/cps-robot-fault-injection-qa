#!/usr/bin/env python3
"""정적 분석 CI 게이트 — cppcheck(C) · ruff · mypy · bandit(Python).

두 층으로 나눠 돌린다.

  1) strict — ``experiments/static_analysis/`` 안의 결함 샘플(buggy)과 수정본(fixed)에
     대해 도구별 기대 검출 행렬을 검증한다. 하나라도 어긋나면 종료 코드 1.
       · cppcheck : buggy 에서 7개 규칙 ID 검출 · fixed 0건(억제 1건 포함)
       · ruff     : buggy 에서 8개 규칙 검출 · fixed 0건
       · mypy     : buggy 에서 5개 오류 코드 검출 · fixed 0건 (--strict)
       · bandit   : buggy 에서 6개 테스트 ID 검출 · fixed 0건
       · self     : gate_static.py 자신도 같은 ruff·mypy·bandit 엄격 설정으로 0건
     ``--advanced-only`` 는 심화 C 샘플(advanced_*.c) 7개 규칙 ID 만 따로 검사한다.
     ``--advanced-python-only`` 는 심화 Python 샘플(advanced_*.py) 11종을
     ruff·mypy·bandit 으로 따로 검사한다(정적 분석 QA #4).
  2) repo — 기존 레거시 폴더(experiments·sim·fault_injector·qa·tests·cpp)에 대한
     정보성 요약. 실패해도 종료 코드에 영향을 주지 않는다(CI 노이즈 방지).

산출물은 ``reports/static-analysis/`` 아래(gitignore 대상)에만 쓴다::

    python3 experiments/static_analysis/gate_static.py
    python3 experiments/static_analysis/gate_static.py --repo-report
    python3 experiments/static_analysis/gate_static.py --repo-only \\
        --json reports/static-analysis/repo.json
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import platform
import shutil
import subprocess  # nosec B404 - 사유: 외부 정적 분석 도구를 자식 프로세스로 실행해야 한다.
import sys
import time
import xml.etree.ElementTree as ET  # noqa: N817  # nosec B405 - 사유: 로컬 cppcheck XML만 읽는다
from collections import Counter
from collections.abc import Sequence
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
SELF = Path(__file__).resolve()

C_DIR = HERE / "c_samples"
PY_DIR = HERE / "python_samples"
DEFAULT_JSON = ROOT / "reports" / "static-analysis" / "run.json"

CPPCHECK_ENABLE = "warning,style,performance,portability"
RUFF_SELECT_STRICT = "E,F,W,B,S,UP,I,ANN"
RUFF_SELECT_REPO = "E,F,W,B,S,UP,I"
REPO_PY_TARGETS = ("fault_injector", "sim", "experiments")
REPO_BANDIT_TARGETS = ("experiments", "sim", "fault_injector", "qa", "tests", "cpp")
REPO_CPP_TARGET = "cpp/safety_monitor/src"
TOOL_NAMES = ("cppcheck", "ruff", "mypy", "bandit")

# 도구별 "반드시 검출돼야 하는" 규칙 — 결함 샘플의 각 결함 범주에 하나씩 대응한다.
REQUIRED_IDS: dict[str, tuple[str, ...]] = {
    "cppcheck": (
        "nullPointer",             # NULL 역참조
        "arrayIndexOutOfBounds",   # 배열 경계 초과
        "uninitvar",               # 미초기화 변수
        "bufferAccessOutOfBounds", # 버퍼 경계 초과
        "shiftNegative",           # 정수/부호 시프트 위험
        "memleak",                 # 메모리 누수
        "zerodivcond",             # 0으로 나누기
    ),
    "ruff": (
        "F401",  # 사용하지 않는 import
        "F841",  # 사용하지 않는 지역 변수
        "E722",  # 맨 except
        "B006",  # 가변 기본 인자
        "S105",  # 하드코딩 비밀번호
        "S301",  # pickle 역직렬화
        "S307",  # eval
        "S602",  # subprocess + shell=True
    ),
    "mypy": (
        "type-arg",      # 제네릭 인자 누락
        "no-any-return",  # Any 반환
        "index",          # Optional 인덱싱
        "return-value",   # 반환형 불일치
        "operator",       # 연산자 타입 불일치
    ),
    "bandit": (
        "B105",  # 하드코딩 비밀번호
        "B108",  # 고정 임시 경로(/tmp)
        "B301",  # pickle
        "B307",  # eval
        "B311",  # 비암호학적 난수
        "B602",  # shell=True
    ),
}

# C 수정본이 정당한 사유로 억제하는 규칙(억제 예시가 실제로 존재하는지 확인용).
SUPPRESSED_IN_FIXED: dict[str, str] = {
    "cppcheck-suppress unreadVariable": "사유:",
}

# 정적 분석 QA #3 — 심화 C 샘플(advanced_buggy.c)에서 반드시 검출돼야 하는 규칙 ID.
# 기존 REQUIRED_IDS["cppcheck"] 7개와 겹치지 않는 심화 결함 7종이다.
ADVANCED_CPPCHECK_IDS: tuple[str, ...] = (
    "pointerSize",              # sizeof(pointer) 오용
    "deallocuse",               # 해제 후 사용(use-after-free)
    "doubleFree",               # 이중 해제
    "returnDanglingLifetime",   # 지역 변수(스택) 주소 반환
    "knownConditionTrueFalse",  # signed/unsigned 래핑 검사(항상 거짓)
    "unsignedLessThanZero",     # unsigned < 0 비교
    "memsetValueOutOfRange",    # memset 채움값 범위 초과
)

# 정적 분석 QA #4 — 심화 Python 샘플(advanced_buggy.py)의 필수 검출 규칙 ID.
# 기존 REQUIRED_IDS 와 겹치지 않는 심화 결함 11종(보안 6 · 타입 5)이다.
ADVANCED_PY_REQUIRED_IDS: dict[str, tuple[str, ...]] = {
    "ruff": (
        "S605",    # os.system — 셸 명령 인젝션
        "S506",    # yaml.load(Loader=Loader) — 안전하지 않은 역직렬화
        "S324",    # hashlib.md5 — 약한 해시
        "S306",    # tempfile.mktemp — 안전하지 않은 임시 파일
        "S110",    # try/except/pass — 예외 삼킴
        "S608",    # SQL f-string — 문자열 기반 쿼리 구성
        "ANN001",  # 함수 매개변수 타입 주석 누락
        "ANN201",  # 공개 함수 반환형 주석 누락
    ),
    "mypy": (
        "union-attr",      # Optional 속성 접근
        "arg-type",        # Optional 을 int() 에 전달
        "no-untyped-def",  # 타입 없는 함수 정의
        "call-arg",        # 인자 수 불일치 호출
        "var-annotated",   # 빈 리스트 타입 주석 누락
    ),
    "bandit": (
        "B605",  # os.system
        "B506",  # yaml.load
        "B324",  # hashlib.md5
        "B306",  # tempfile.mktemp
        "B110",  # try/except/pass
        "B608",  # SQL 문자열 쿼리
    ),
}
ADVANCED_PY_TOOLS: tuple[str, ...] = ("ruff", "mypy", "bandit")


@dataclass(frozen=True)
class Finding:
    """도구 하나가 보고한 항목 하나(규칙 ID·위치·메시지)."""

    tool: str
    rule: str
    severity: str
    file: str
    line: int
    message: str
    cwe: int | None = None


# ── 파서(순수 함수: 단위 테스트 대상) ───────────────────────────────────────

def parse_cppcheck_xml(xml_text: str) -> list[Finding]:
    """cppcheck ``--xml --xml-version=2`` 출력을 Finding 목록으로 바꾼다."""
    text = xml_text.strip()
    if not text:
        return []
    # 사유: 로컬 cppcheck가 방금 만든 XML 출력만 읽는다(외부 입력 아님).
    root = ET.fromstring(text)  # noqa: S314  # nosec B314
    findings: list[Finding] = []
    for err in root.iter("error"):
        rule = err.attrib.get("id", "")
        severity = err.attrib.get("severity", "")
        message = err.attrib.get("msg", "")
        cwe_raw = err.attrib.get("cwe", "")
        cwe = int(cwe_raw) if cwe_raw.isdigit() else None
        loc = err.find("location")
        file_name = loc.attrib.get("file", "") if loc is not None else ""
        line_raw = loc.attrib.get("line", "0") if loc is not None else "0"
        line = int(line_raw) if line_raw.isdigit() else 0
        findings.append(
            Finding("cppcheck", rule, severity, file_name, line, message, cwe)
        )
    return findings


def parse_ruff_json(text: str) -> list[Finding]:
    """ruff ``--output-format json`` 출력을 Finding 목록으로 바꾼다."""
    data = json.loads(text) if text.strip() else []
    if not isinstance(data, list):
        return []
    findings: list[Finding] = []
    for item in data:
        if not isinstance(item, dict):
            continue
        code = item.get("code")
        rule = str(code) if code else "RUF"
        message = str(item.get("message", ""))
        filename = str(item.get("filename", ""))
        loc = item.get("location")
        line = 0
        if isinstance(loc, dict):
            row = loc.get("row", 0)
            line = int(row) if isinstance(row, int) else 0
        findings.append(Finding("ruff", rule, "error", filename, line, message))
    return findings


def parse_mypy_json_lines(text: str) -> list[Finding]:
    """mypy ``--output=json``(한 줄 한 JSON) 출력을 Finding 목록으로 바꾼다."""
    findings: list[Finding] = []
    for raw in text.splitlines():
        line_text = raw.strip()
        if not line_text.startswith("{"):
            continue
        try:
            item = json.loads(line_text)
        except json.JSONDecodeError:
            continue
        if not isinstance(item, dict):
            continue
        code = item.get("code")
        rule = str(code) if code else "mypy"
        severity = str(item.get("severity", "error"))
        filename = str(item.get("file", ""))
        line_no = item.get("line", 0)
        line = int(line_no) if isinstance(line_no, int) else 0
        message = str(item.get("message", ""))
        findings.append(Finding("mypy", rule, severity, filename, line, message))
    return findings


def parse_bandit_json(text: str) -> list[Finding]:
    """bandit ``-f json`` 출력을 Finding 목록으로 바꾼다."""
    start = text.find("{")
    if start < 0:
        return []
    data = json.loads(text[start:])
    if not isinstance(data, dict):
        return []
    results = data.get("results", [])
    if not isinstance(results, list):
        return []
    findings: list[Finding] = []
    for item in results:
        if not isinstance(item, dict):
            continue
        rule = str(item.get("test_id", ""))
        severity = str(item.get("issue_severity", "")).lower()
        filename = str(item.get("filename", ""))
        line_no = item.get("line_number", 0)
        line = int(line_no) if isinstance(line_no, int) else 0
        message = str(item.get("issue_text", "")).strip()
        findings.append(Finding("bandit", rule, severity, filename, line, message))
    return findings


# ── 도구 실행 ───────────────────────────────────────────────────────────────

def _run(
    cmd: Sequence[str], cwd: Path | None = None, timeout: int = 300
) -> subprocess.CompletedProcess[str]:
    """외부 명령을 셸 없이 인자 배열로 실행한다(출력은 텍스트로 회수)."""
    proc = subprocess.run(  # noqa: S603  # nosec B603 - 사유: 셸을 거치지 않고 인자 배열로만 실행한다
        list(cmd),
        cwd=str(cwd) if cwd is not None else None,
        capture_output=True,
        text=True,
        timeout=timeout,
        check=False,
    )
    return proc


def resolve_tool(name: str) -> list[str] | None:
    """도구 실행 명령을 찾는다. 파이썬 도구는 현재 인터프리터 ``-m`` 으로도 시도한다."""
    found = shutil.which(name)
    if found is not None:
        return [found]
    if name in ("ruff", "mypy", "bandit"):
        probe = _run([sys.executable, "-m", name, "--version"], timeout=60)
        if probe.returncode == 0:
            return [sys.executable, "-m", name]
    return None


def tool_version(name: str) -> str | None:
    """도구 버전 문자열(첫 줄). 없으면 None."""
    cmd = resolve_tool(name)
    if cmd is None:
        return None
    proc = _run([*cmd, "--version"], timeout=60)
    first = proc.stdout.strip().splitlines()
    if first:
        return first[0].strip()
    return None


def scan_cppcheck(target: Path) -> list[Finding]:
    """cppcheck 를 XML 로 돌려 Finding 목록을 돌려준다."""
    cmd = resolve_tool("cppcheck")
    if cmd is None:
        raise RuntimeError("cppcheck not found")
    proc = _run([
        *cmd,
        f"--enable={CPPCHECK_ENABLE}",
        "--inline-suppr",
        "--suppress=missingIncludeSystem",
        "--quiet",
        "--xml",
        "--xml-version=2",
        str(target),
    ])
    # cppcheck는 XML 보고서를 stdout 이 아니라 stderr 로 내보낸다.
    return parse_cppcheck_xml(proc.stderr or proc.stdout)


def scan_cpp_repo() -> list[Finding]:
    """레거시 C++ 모듈(cpp/safety_monitor)에 대한 정보성 cppcheck."""
    cmd = resolve_tool("cppcheck")
    if cmd is None:
        raise RuntimeError("cppcheck not found")
    proc = _run([
        *cmd,
        f"--enable={CPPCHECK_ENABLE}",
        "--std=c++17",
        "--suppress=missingIncludeSystem",
        "--quiet",
        "--xml",
        "--xml-version=2",
        "-I",
        "cpp/safety_monitor/include",
        REPO_CPP_TARGET,
    ], cwd=ROOT)
    return parse_cppcheck_xml(proc.stderr or proc.stdout)


def scan_ruff(target: Path, select: str = RUFF_SELECT_STRICT) -> list[Finding]:
    """ruff check 결과를 JSON 으로 파싱한다(지적이 있으면 반환 코드 1)."""
    cmd = resolve_tool("ruff")
    if cmd is None:
        raise RuntimeError("ruff not found")
    proc = _run([
        *cmd, "check", "--no-cache", "--select", select,
        "--output-format", "json", str(target),
    ])
    return parse_ruff_json(proc.stdout)


def scan_ruff_repo() -> list[Finding]:
    """레거시 저장소 전체에 대한 정보성 ruff(신규 static_analysis 샘플은 제외)."""
    cmd = resolve_tool("ruff")
    if cmd is None:
        raise RuntimeError("ruff not found")
    proc = _run([
        *cmd, "check", "--no-cache", "--select", RUFF_SELECT_REPO,
        "--output-format", "json", "--exclude", "experiments/static_analysis", ".",
    ], cwd=ROOT)
    return parse_ruff_json(proc.stdout)


def scan_mypy(target: Path, strict: bool = True) -> list[Finding]:
    """mypy 결과를 JSON 라인으로 파싱한다."""
    cmd = resolve_tool("mypy")
    if cmd is None:
        raise RuntimeError("mypy not found")
    args = [
        *cmd, "--no-incremental", "--python-version", "3.12",
        "--output=json", "--no-error-summary",
    ]
    if strict:
        args.append("--strict")
    args.append(str(target))
    proc = _run(args)
    return parse_mypy_json_lines(proc.stdout)


def scan_mypy_repo() -> list[Finding]:
    """레거시 파이썬 폴더에 대한 정보성 mypy(비엄격).

    ``--no-site-packages`` 로 사이트 패키지(서드파티 스텁)를 보지 않는다. CI 러너에는
    ruff·mypy·bandit·pytest 만 설치되어 로컬 환경과 결과가 달랐는데(514 vs 462건),
    이 플래그를 끼면 양쪽 모두 462건으로 같아져 래칫 기준선이 흔들리지 않는다.
    ``--exclude`` 로 엄격 게이트 대상(``experiments/static_analysis``)을 뺀다 —
    ruff·bandit repo 스캔과 같은 경계라 새 심화 샘플을 넣어도 레거시 래칫 수치가
    흔들리지 않는다(제외 전 462 → 제외 후 459건, 차이 3건은
    buggy_samples.py 의 타입 오류).
    """
    cmd = resolve_tool("mypy")
    if cmd is None:
        raise RuntimeError("mypy not found")
    strict_scope = HERE.relative_to(ROOT).as_posix()
    proc = _run([
        *cmd, "--no-incremental", "--ignore-missing-imports", "--no-site-packages",
        "--explicit-package-bases", "--exclude", strict_scope,
        "--output=json", "--no-error-summary",
        *REPO_PY_TARGETS,
    ], cwd=ROOT)
    return parse_mypy_json_lines(proc.stdout)


def scan_bandit(target: Path) -> list[Finding]:
    """bandit 결과를 JSON 으로 파싱한다(지적이 있으면 반환 코드 1)."""
    cmd = resolve_tool("bandit")
    if cmd is None:
        raise RuntimeError("bandit not found")
    proc = _run([*cmd, "-q", "-f", "json", str(target)])
    return parse_bandit_json(proc.stdout)


def scan_bandit_repo() -> list[Finding]:
    """레거시 저장소(파이썬 폴더 전체)에 대한 정보성 bandit."""
    cmd = resolve_tool("bandit")
    if cmd is None:
        raise RuntimeError("bandit not found")
    proc = _run([
        *cmd, "-q", "-r", "-f", "json",
        "--exclude", "experiments/static_analysis", *REPO_BANDIT_TARGETS,
    ], cwd=ROOT)
    return parse_bandit_json(proc.stdout)


# ── 게이트 판정 ──────────────────────────────────────────────────────────────

def count_by(findings: Sequence[Finding]) -> dict[str, int]:
    """규칙 ID 별 검출 수."""
    return dict(sorted(Counter(f.rule for f in findings).items()))


def evaluate_tool(
    tool: str,
    buggy: Sequence[Finding],
    fixed: Sequence[Finding],
    required: Sequence[str],
) -> dict[str, Any]:
    """한 도구의 기대 검출 행렬을 판정한다: 버그본 필수 ID 전부 검출 + 수정본 0건."""
    detected = sorted({f.rule for f in buggy})
    missing = [rule for rule in required if rule not in detected]
    fixed_ids = sorted({f.rule for f in fixed})
    ok = not missing and len(fixed) == 0
    return {
        "required_ids": list(required),
        "detected_ids": detected,
        "missing_ids": missing,
        "buggy_total": len(buggy),
        "buggy_by_id": count_by(buggy),
        "fixed_total": len(fixed),
        "fixed_by_id": count_by(fixed),
        "fixed_ids": fixed_ids,
        "ok": ok,
        "buggy_findings": [asdict(f) for f in buggy],
        "fixed_findings": [asdict(f) for f in fixed],
    }


def check_suppression_example(fixed_c: str) -> dict[str, Any]:
    """C 수정본에 정당한 억제 예시(``cppcheck-suppress`` + 사유 주석)가 있는지 본다."""
    lines = fixed_c.splitlines()
    hits: list[dict[str, Any]] = []
    for i, line in enumerate(lines):
        stripped = line.strip()
        for marker, reason_prefix in SUPPRESSED_IN_FIXED.items():
            if marker in stripped and f"// {marker}" in stripped:
                next_line = lines[i + 1].strip() if i + 1 < len(lines) else ""
                has_reason = next_line.startswith("//") and reason_prefix in next_line
                hits.append({"line": i + 1, "marker": marker, "has_reason": has_reason})
    return {"ok": bool(hits) and all(h["has_reason"] for h in hits), "hits": hits}


def evaluate_self(
    ruff_findings: Sequence[Finding],
    mypy_findings: Sequence[Finding],
    bandit_findings: Sequence[Finding],
) -> dict[str, Any]:
    """게이트 스크립트 자신이 ruff·mypy --strict·bandit 엄격 설정에서 0건인지 본다."""
    return {
        "ruff": {"total": len(ruff_findings), "by_id": count_by(ruff_findings),
                 "findings": [asdict(f) for f in ruff_findings]},
        "mypy": {"total": len(mypy_findings), "by_id": count_by(mypy_findings),
                 "findings": [asdict(f) for f in mypy_findings]},
        "bandit": {"total": len(bandit_findings), "by_id": count_by(bandit_findings),
                   "findings": [asdict(f) for f in bandit_findings]},
        "ok": not ruff_findings and not mypy_findings and not bandit_findings,
    }


def run_strict() -> dict[str, Any]:
    """결함 샘플·수정본·게이트 스크립트에 대한 엄격 게이트를 돌린다."""
    c_buggy_path = C_DIR / "buggy_samples.c"
    c_fixed_path = C_DIR / "fixed_samples.c"
    py_buggy_path = PY_DIR / "buggy_samples.py"
    py_fixed_path = PY_DIR / "fixed_samples.py"

    c_buggy = scan_cppcheck(c_buggy_path)
    c_fixed = scan_cppcheck(c_fixed_path)
    results: dict[str, Any] = {
        "cppcheck": evaluate_tool(
            "cppcheck", c_buggy, c_fixed, REQUIRED_IDS["cppcheck"]
        ),
        "ruff": evaluate_tool(
            "ruff",
            scan_ruff(py_buggy_path),
            scan_ruff(py_fixed_path),
            REQUIRED_IDS["ruff"],
        ),
        "mypy": evaluate_tool(
            "mypy",
            scan_mypy(py_buggy_path, strict=True),
            scan_mypy(py_fixed_path, strict=True),
            REQUIRED_IDS["mypy"],
        ),
        "bandit": evaluate_tool(
            "bandit",
            scan_bandit(py_buggy_path),
            scan_bandit(py_fixed_path),
            REQUIRED_IDS["bandit"],
        ),
    }
    suppression = check_suppression_example(c_fixed_path.read_text(encoding="utf-8"))
    self_check = evaluate_self(
        scan_ruff(SELF),
        scan_mypy(SELF, strict=True),
        scan_bandit(SELF),
    )
    ok = (
        all(bool(results[t]["ok"]) for t in TOOL_NAMES)
        and bool(suppression["ok"])
        and bool(self_check["ok"])
    )
    return {"tools": results, "suppression": suppression, "self": self_check, "ok": ok}


def run_advanced() -> dict[str, Any]:
    """심화 C 샘플(advanced_*.c)만 따로 검사한다(정적 분석 QA #3)."""
    buggy = scan_cppcheck(C_DIR / "advanced_buggy.c")
    fixed = scan_cppcheck(C_DIR / "advanced_fixed.c")
    return evaluate_tool("cppcheck", buggy, fixed, ADVANCED_CPPCHECK_IDS)


def run_advanced_python() -> dict[str, Any]:
    """심화 Python 샘플(advanced_*.py)만 따로 검사한다(정적 분석 QA #4)."""
    buggy_path = PY_DIR / "advanced_buggy.py"
    fixed_path = PY_DIR / "advanced_fixed.py"
    tools: dict[str, Any] = {
        "ruff": evaluate_tool(
            "ruff",
            scan_ruff(buggy_path),
            scan_ruff(fixed_path),
            ADVANCED_PY_REQUIRED_IDS["ruff"],
        ),
        "mypy": evaluate_tool(
            "mypy",
            scan_mypy(buggy_path, strict=True),
            scan_mypy(fixed_path, strict=True),
            ADVANCED_PY_REQUIRED_IDS["mypy"],
        ),
        "bandit": evaluate_tool(
            "bandit",
            scan_bandit(buggy_path),
            scan_bandit(fixed_path),
            ADVANCED_PY_REQUIRED_IDS["bandit"],
        ),
    }
    ok = all(bool(tools[tool]["ok"]) for tool in ADVANCED_PY_TOOLS)
    return {"tools": tools, "ok": ok}


def run_repo_report() -> dict[str, Any]:
    """레거시 저장소 현황 요약(정보성 — 실패해도 게이트를 막지 않는다)."""
    report: dict[str, Any] = {}
    scanners: dict[str, Any] = {
        "cppcheck": scan_cpp_repo,
        "ruff": scan_ruff_repo,
        "mypy": scan_mypy_repo,
        "bandit": scan_bandit_repo,
    }
    for tool, scanner in scanners.items():
        started = time.monotonic()
        try:
            found = scanner()
            report[tool] = {
                "ok": True,
                "total": len(found),
                "by_id": count_by(found),
                "files": len({f.file for f in found}),
                "seconds": round(time.monotonic() - started, 2),
                "findings": [asdict(f) for f in found[:200]],
            }
        except Exception as exc:  # noqa: BLE001 - 정보성 요약이라 도구 실패를 기록만 한다
            report[tool] = {
                "ok": False,
                "error": f"{type(exc).__name__}: {exc}",
                "total": 0,
                "by_id": {},
                "files": 0,
                "seconds": round(time.monotonic() - started, 2),
                "findings": [],
            }
    return report


# ── 요약 출력 ────────────────────────────────────────────────────────────────

def _fmt_counts(counts: dict[str, int]) -> str:
    if not counts:
        return "-"
    return " · ".join(f"{k} {v}" for k, v in counts.items())


def strict_markdown(strict: dict[str, Any], environment: dict[str, Any]) -> str:
    """CI Step Summary/블로그 수치 대조용 마크다운 요약."""
    lines = ["### 정적 분석 엄격 게이트 — " + ("PASS" if strict["ok"] else "FAIL"), ""]
    lines.append("| 도구 | 버전 | 버그본 | 버그본 규칙 | 누락 | 수정본 | 판정 |")
    lines.append("|---|---|---|---|---|---|---|")
    tools = strict["tools"]
    for tool in TOOL_NAMES:
        row = tools[tool]
        ver = environment["tools"].get(tool) or "없음"
        verdict = "PASS" if row["ok"] else "FAIL"
        missing = ",".join(row["missing_ids"]) or "-"
        lines.append(
            f"| {tool} | {ver} | {row['buggy_total']} "
            f"| {_fmt_counts(row['buggy_by_id'])} "
            f"| {missing} | {row['fixed_total']} | {verdict} |"
        )
    sup = strict["suppression"]
    lines.append("")
    lines.append(f"- 억제 예시(C 수정본): {'PASS' if sup['ok'] else 'FAIL'} "
                 f"({', '.join(h['marker'] for h in sup['hits']) or '없음'})")
    self_ok = "PASS" if strict["self"]["ok"] else "FAIL"
    lines.append(f"- 게이트 스크립트 자체(ruff·mypy --strict·bandit): {self_ok}")
    return "\n".join(lines) + "\n"


def repo_markdown(repo: dict[str, Any]) -> str:
    """레거시 저장소 정보성 요약 마크다운."""
    lines = ["### 기존 저장소 정적 분석 현황(정보성 · 비차단)", ""]
    lines.append("| 도구 | 검출 | 규칙 | 파일 | 비고 |")
    lines.append("|---|---|---|---|---|")
    for tool in TOOL_NAMES:
        row = repo.get(tool)
        if not isinstance(row, dict):
            continue
        seconds = row.get("seconds", 0)
        note = str(row.get("error", ""))[:80] if not row.get("ok") else f"{seconds} s"
        lines.append(
            f"| {tool} | {row.get('total', 0)} | {_fmt_counts(row.get('by_id', {}))} "
            f"| {row.get('files', 0)} | {note} |"
        )
    return "\n".join(lines) + "\n"


def advanced_markdown(row: dict[str, Any], environment: dict[str, Any]) -> str:
    """심화 C 샘플 게이트의 마크다운 요약."""
    ver = environment["tools"].get("cppcheck") or "없음"
    verdict = "PASS" if row["ok"] else "FAIL"
    missing = ",".join(row["missing_ids"]) or "-"
    lines = [f"### cppcheck 심화 결함 샘플 게이트 — {verdict}", ""]
    lines.append("| 대상 | 검출 | 규칙별 | 누락 | 판정 |")
    lines.append("|---|---|---|---|---|")
    lines.append(
        f"| advanced_buggy.c | {row['buggy_total']} | "
        f"{_fmt_counts(row['buggy_by_id'])} | {missing} | {verdict} |"
    )
    lines.append(
        f"| advanced_fixed.c | {row['fixed_total']} | "
        f"{_fmt_counts(row['fixed_by_id'])} | - | "
        f"{'PASS' if row['fixed_total'] == 0 else 'FAIL'} |"
    )
    lines.append("")
    lines.append(f"- cppcheck 버전: {ver}")
    return "\n".join(lines) + "\n"


def advanced_python_markdown(
    row: dict[str, Any], environment: dict[str, Any]
) -> str:
    """심화 Python 샘플 게이트의 마크다운 요약."""
    verdict = "PASS" if row["ok"] else "FAIL"
    lines = [f"### Python 심화 결함 샘플 게이트 — {verdict}", ""]
    lines.append("| 도구 | 버전 | 버그본 | 규칙별 | 누락 | 수정본 | 판정 |")
    lines.append("|---|---|---|---|---|---|---|")
    for tool in ADVANCED_PY_TOOLS:
        item = row["tools"][tool]
        ver = environment["tools"].get(tool) or "없음"
        missing = ",".join(item["missing_ids"]) or "-"
        tool_verdict = "PASS" if item["ok"] else "FAIL"
        lines.append(
            f"| {tool} | {ver} | {item['buggy_total']} "
            f"| {_fmt_counts(item['buggy_by_id'])} | {missing} "
            f"| {item['fixed_total']} | {tool_verdict} |"
        )
    lines.append("")
    lines.append(
        "- 심화 결함 11종(보안 6 · 타입 5): os.system · yaml.load(Loader) · md5 · "
        "mktemp · except-pass · SQL f-string · Optional 속성/인자 · 타입 누락 · "
        "인자 수 · 빈 리스트 주석"
    )
    return "\n".join(lines) + "\n"


def collect_environment() -> dict[str, Any]:
    """실행 환경(버전) 기록 — 글의 수치는 이 값을 함께 적는다."""
    return {
        "python": platform.python_version(),
        "platform": platform.platform(),
        "machine": platform.machine(),
        "tools": {name: tool_version(name) for name in TOOL_NAMES},
    }


# ── 진입점 ───────────────────────────────────────────────────────────────────

def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(
        description="정적 분석 CI 게이트 (cppcheck · ruff · mypy · bandit)"
    )
    ap.add_argument(
        "--repo-report", action="store_true",
        help="strict 게이트 뒤에 레거시 저장소 정보성 요약도 돌린다",
    )
    ap.add_argument(
        "--repo-only", action="store_true",
        help="strict 게이트 없이 레거시 저장소 정보성 요약만 돌린다",
    )
    ap.add_argument(
        "--advanced-only", action="store_true",
        help="strict 대신 심화 C 샘플(advanced_*.c) 게이트만 돌린다",
    )
    ap.add_argument(
        "--advanced-python-only", action="store_true",
        help="strict 대신 심화 Python 샘플(advanced_*.py) 게이트만 돌린다",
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
    missing_tools = [name for name in TOOL_NAMES if environment["tools"][name] is None]
    if missing_tools:
        print(f"[static-gate] 도구 없음: {', '.join(missing_tools)}", file=sys.stderr)
        return 2

    payload: dict[str, Any] = {
        "generated_at": started.isoformat(timespec="seconds"),
        "environment": environment,
    }
    md_parts: list[str] = []

    exit_code = 0
    if args.advanced_only:
        advanced = run_advanced()
        payload["advanced"] = advanced
        md_parts.append(advanced_markdown(advanced, environment))
        exit_code = 0 if advanced["ok"] else 1
    elif args.advanced_python_only:
        advanced_py = run_advanced_python()
        payload["advanced_python"] = advanced_py
        md_parts.append(advanced_python_markdown(advanced_py, environment))
        exit_code = 0 if advanced_py["ok"] else 1
    elif not args.repo_only:
        strict = run_strict()
        payload["strict"] = strict
        md_parts.append(strict_markdown(strict, environment))
        exit_code = 0 if strict["ok"] else 1

    if (
        (args.repo_report or args.repo_only)
        and not args.advanced_only
        and not args.advanced_python_only
    ):
        repo = run_repo_report()
        payload["repo"] = repo
        md_parts.append(repo_markdown(repo))

    payload["seconds"] = round(time.monotonic() - t0, 2)
    payload["ok"] = exit_code == 0

    json_path = Path(args.json_path)
    if not json_path.is_absolute():
        json_path = ROOT / json_path
    json_path.parent.mkdir(parents=True, exist_ok=True)
    json_text = json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True)
    json_path.write_text(json_text, encoding="utf-8")

    md_text = "\n".join(md_parts)
    if args.md_path:
        md_path = Path(args.md_path)
        if not md_path.is_absolute():
            md_path = ROOT / md_path
        md_path.parent.mkdir(parents=True, exist_ok=True)
        md_path.write_text(md_text, encoding="utf-8")
    print(md_text)
    print(
        f"[static-gate] run.json → {json_path} "
        f"({payload['seconds']} s) · exit {exit_code}"
    )
    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
