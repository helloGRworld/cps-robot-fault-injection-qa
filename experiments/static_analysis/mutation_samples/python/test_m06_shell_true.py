"""M06 동적 테스트 — shell=True 로도 echo 결과는 그대로이다."""

from m06_shell_true import echo_text


def test_echo_returns_text() -> None:
    assert echo_text("hello") == "hello"
