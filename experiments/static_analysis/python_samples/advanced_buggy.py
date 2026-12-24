"""정적 분석 게이트 학습용 심화 Python 결함 샘플 — ruff·mypy·bandit 이 잡는 패턴.

기존 ``buggy_samples.py`` 8범주와 겹치지 않는 심화 결함 11종(보안 6 · 타입 5)을
단순화한 함수로 담았다. 각 결함마다 ``# expect: <도구> <규칙 ID>`` 주석으로
기대 검출을 표시한다.
"""

from __future__ import annotations

import hashlib
import os
import sqlite3
import tempfile

import yaml  # type: ignore[import-untyped]  # PyYAML 타입 스텁이 설치돼 있지 않다


def run_shell(command: str) -> int:
    """[1] os.system 셸 명령 인젝션 — 문자열 명령을 그대로 셸에 넘긴다."""
    # expect: ruff S605 · bandit B605
    return os.system(command)


def load_config(raw: str) -> object:
    """[2] yaml.load(Loader=Loader) — 임의 객체를 만드는 안전하지 않은 역직렬화."""
    # expect: ruff S506 · bandit B506
    return yaml.load(raw, Loader=yaml.Loader)


def file_digest(data: bytes) -> str:
    """[3] hashlib.md5 — 무결성·서명 판단에 쓰면 안 되는 약한 해시."""
    # expect: ruff S324 · bandit B324
    return hashlib.md5(data).hexdigest()


def scratch_path(prefix: str) -> str:
    """[4] tempfile.mktemp — 경로 예측·경쟁 조건이 있는 안전하지 않은 임시 파일."""
    # expect: ruff S306 · bandit B306
    return tempfile.mktemp(prefix=prefix)


def parse_or_default(raw: str) -> int:
    """[5] except Exception: pass — 예외를 삼키는 넓은 예외 처리."""
    try:
        return int(raw)
    except Exception:  # expect: ruff S110 · bandit B110
        pass
    return 0


def find_device(conn: sqlite3.Connection, name: str) -> list[tuple[object, ...]]:
    """[6] SQL f-string — 사용자 값을 문자열 쿼리에 그대로 끼워 넣는다."""
    query = f"SELECT id, state FROM devices WHERE name = '{name}'"
    # expect: ruff S608 · bandit B608
    return conn.execute(query).fetchall()


def normalize_record(record: str | None) -> str:
    """[7] Optional 속성 접근 — None 일 수 있는 값에 .strip() 을 호출한다."""
    # expect: mypy union-attr
    return record.strip()


def parse_limit(raw: str | None) -> int:
    """[8] Optional 을 int() 에 전달 — None 분기 없이 int(None) 이 가능한 타입."""
    # expect: mypy arg-type
    return int(raw)


def parse_metric(raw):  # expect: ruff ANN001 · mypy no-untyped-def
    """[9] 타입 없는 함수 정의 — 매개변수·반환형 주석이 모두 없다."""
    # expect: ruff ANN201 · mypy no-untyped-def
    return int(raw)


def format_voltage(value: int, unit: str) -> str:
    """단위를 붙여 전압 문자열을 만든다."""
    return f"{value}{unit}"


def format_reading(value: int) -> str:
    """[10] 인자 수 불일치 — 필수 인자(unit)를 빠뜨리고 호출한다."""
    # expect: mypy call-arg
    return format_voltage(value)


def collect_tags() -> list[str]:
    """[11] 빈 리스트 타입 주석 누락 — 원소 타입을 추론할 수 없다."""
    # expect: mypy var-annotated
    tags = []
    return tags
