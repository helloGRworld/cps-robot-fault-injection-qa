"""뮤턴트 M06 — 인자 배열 실행을 shell=True 문자열 실행으로 바꿨다."""

import subprocess


def echo_text(text: str) -> str:
    proc = subprocess.run(
        f"echo {text}",
        shell=True,
        capture_output=True,
        text=True,
        check=False,
    )
    return proc.stdout.strip()
