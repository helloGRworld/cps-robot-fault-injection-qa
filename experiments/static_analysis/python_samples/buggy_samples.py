"""정적 분석 게이트 학습용 결함 샘플 — ruff·mypy·bandit 이 각각 잡는 패턴.

각 결함마다 ``# expect: <도구> <규칙 ID>`` 주석으로 기대 검출을 표시한다.
"""

import os  # expect: ruff F401
import pickle  # expect: bandit B403
import random
import subprocess  # expect: bandit B404
import tempfile  # expect: ruff F401


def load_cached_state(blob: bytes) -> dict:  # expect: mypy type-arg
    # expect: ruff S301 · bandit B301
    return pickle.loads(blob)  # expect: mypy no-any-return


def run_diagnostic(cmd: str) -> int:
    # expect: ruff S602 · bandit B602
    return subprocess.call(cmd, shell=True)


def evaluate_expression(expr: str) -> int:
    # expect: ruff S307 · bandit B307
    return eval(expr)  # expect: mypy no-any-return


def pick_backoff_ms(attempt: int) -> int:
    # expect: ruff S311 · bandit B311
    return random.randint(100, 1000) * attempt


def save_token(token: str) -> None:
    # expect: ruff S105 · bandit B105
    password = "admin1234"
    # expect: ruff S108 · bandit B108
    with open(f"/tmp/{token}.cfg", "w") as handle:
        handle.write(password)


def fetch(retries: list = []) -> int:  # expect: ruff B006 · mypy type-arg
    # expect: ruff F841
    unused_count = len(retries)
    return 0


def parse_port(raw: str) -> int:
    try:
        return int(raw)
    except:  # expect: ruff E722 (bare except)
        return 0


def handler(payload: dict | None) -> str:  # expect: mypy type-arg
    # expect: mypy index
    return payload["frame"].decode()


def scale_limit(limit: int) -> str:
    # expect: mypy return-value
    return limit * 2


def scale_register(raw: int) -> int:
    # expect: mypy operator
    return int("0x" + raw)
