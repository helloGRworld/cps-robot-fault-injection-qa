"""M03 동적 테스트 — 재시도 한도 경계(3회 미만)를 확인한다."""

from m03_wrong_constant import should_retry


def test_retry_limit_boundary() -> None:
    assert should_retry(2) is True
    assert should_retry(3) is False
