"""정적 분석 게이트 학습용 심화 Python 수정본 — ruff·mypy·bandit 모두 0건이어야 한다.

``advanced_buggy.py`` 의 11종(보안 6 · 타입 5)을 같은 도메인 함수 안에서 고친다.
정당한 억제는 셸 없이 인자 배열로만 실행하는 subprocess 3건(S603 · B404 · B603)뿐이고,
``suppressions.json`` 대장에 사유·만료일과 함께 등록돼 있다.
"""

from __future__ import annotations

import hashlib
import shutil
import sqlite3
import subprocess  # nosec B404 - 사유: 셸 없이 인자 배열로만 진단 명령을 실행한다.
import tempfile

import yaml  # type: ignore[import-untyped]  # PyYAML 타입 스텁이 설치돼 있지 않다

DEFAULT_LIMIT = 0


def run_shell(command: str) -> int:
    """셸을 거치지 않고 실행 파일과 인자 배열로 나눠 실행한다."""
    parts = command.split()
    if not parts:
        return 2
    binary = shutil.which(parts[0])
    if binary is None:
        return 127
    proc = subprocess.run([binary, *parts[1:]], check=False)  # noqa: S603  # nosec B603 - 사유: 셸을 거치지 않고 인자 배열로만 실행한다
    return proc.returncode


def load_config(raw: str) -> object:
    """안전 로더(safe_load)로만 YAML 문서를 읽는다."""
    return yaml.safe_load(raw)


def file_digest(data: bytes) -> str:
    """약한 해시(md5) 대신 SHA-256 을 쓴다."""
    return hashlib.sha256(data).hexdigest()


def scratch_path(prefix: str) -> str:
    """안전한 임시 파일 핸들을 만들고 경로만 돌려준다(mktemp 대신)."""
    handle = tempfile.NamedTemporaryFile(prefix=prefix, delete=False)
    handle.close()
    return handle.name


def parse_or_default(raw: str) -> int:
    """구체 예외(ValueError)만 잡고 기본값을 돌려준다."""
    try:
        return int(raw)
    except ValueError:
        return DEFAULT_LIMIT


def find_device(conn: sqlite3.Connection, name: str) -> list[tuple[object, ...]]:
    """바인딩 파라미터(?)로 쿼리와 값을 분리한다."""
    query = "SELECT id, state FROM devices WHERE name = ?"
    return conn.execute(query, (name,)).fetchall()


def normalize_record(record: str | None) -> str:
    """None 을 먼저 걸러 낸다."""
    if record is None:
        return ""
    return record.strip()


def parse_limit(raw: str | None) -> int:
    """None 이면 기본값을 돌려준다."""
    if raw is None:
        return DEFAULT_LIMIT
    return int(raw)


def parse_metric(raw: str) -> int:
    """매개변수·반환형을 모두 명시한다."""
    return int(raw)


def format_voltage(value: int, unit: str) -> str:
    """단위를 붙여 전압 문자열을 만든다."""
    return f"{value}{unit}"


def format_reading(value: int) -> str:
    """필수 인자(단위)까지 넘긴다."""
    return format_voltage(value, "V")


def collect_tags() -> list[str]:
    """빈 컬렉션에도 원소 타입을 명시한다."""
    tags: list[str] = []
    return tags
