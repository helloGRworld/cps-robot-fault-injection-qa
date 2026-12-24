"""M09 동적 테스트 — 빈 목록 경계를 확인하면 ZeroDivisionError 로 죽는다."""

from m09_zero_div_guard import mean


def test_mean_of_values() -> None:
    assert mean([2, 4]) == 3.0


def test_mean_of_empty_is_zero() -> None:
    assert mean([]) == 0.0
