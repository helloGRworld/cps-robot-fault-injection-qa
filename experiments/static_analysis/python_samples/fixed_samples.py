"""정적 분석 게이트 학습용 수정본 — ruff·mypy·bandit 모두 0건이어야 한다."""

from __future__ import annotations

import json
import re
import secrets
import shutil
import subprocess  # nosec B404 - 사유: 셸 없이 인자 배열로 진단 도구를 실행해야 한다.
from pathlib import Path
from typing import Any

TAG_PATTERN = re.compile(r"^[a-z0-9-]{1,32}$")


def parse_state(blob: bytes) -> dict[str, Any]:
    """신뢰 경계 안의 JSON 직렬화 상태만 읽는다(pickle 대신 JSON)."""
    data: object = json.loads(blob.decode("utf-8"))
    if not isinstance(data, dict):
        raise ValueError("state must be a JSON object")
    return data


def run_diagnostic(binary: str, args: list[str]) -> int:
    """진단 도구를 셸 없이 인자 배열로 실행한다."""
    resolved = shutil.which(binary)
    if resolved is None:
        return 127
    proc = subprocess.run([resolved, *args], check=False)  # noqa: S603  # nosec B603 - 사유: 셸을 거치지 않는다
    return proc.returncode


def new_session_token() -> str:
    """암호학적 난수 토큰(하드코딩 비밀번호 대신)."""
    return secrets.token_hex(16)


def fetch(retries: int, tag: str) -> int:
    """재시도 횟수와 태그를 검증한다(가변 기본값·미사용 변수 제거)."""
    if retries < 0:
        return 0
    if not TAG_PATTERN.match(tag):
        raise ValueError("invalid tag")
    return retries


def parse_port(raw: str) -> int:
    """숫자가 아니면 0 을 돌려준다(맨 except 대신 ValueError)."""
    try:
        return int(raw)
    except ValueError:
        return 0


def handler(payload: dict[str, Any] | None) -> str:
    """None 을 먼저 걸러 낸다(union-attr 제거)."""
    if payload is None:
        return ""
    frame = payload.get("frame")
    if not isinstance(frame, str):
        return ""
    return frame


def scale_limit(limit: int) -> int:
    """한도를 2배로 만든다(반환형 불일치 수정)."""
    return limit * 2


def scale_register(raw: str) -> int:
    """16진 문자열 레지스터 값을 십진 정수로 읽는다(arg-type 수정)."""
    return int(raw, 16)


def write_state(path: Path, state: dict[str, Any]) -> None:
    """상태를 임시 파일에 쓰고 원자적으로 교체한다(고정 /tmp 경로 제거)."""
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(state), encoding="utf-8")
    tmp.replace(path)
