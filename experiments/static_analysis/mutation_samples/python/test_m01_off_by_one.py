"""M01 동적 테스트 — 마지막 원소까지 합해야 통과한다."""

from m01_off_by_one import sum_values


def test_sum_values_includes_last_element() -> None:
    assert sum_values([1, 2, 3]) == 6
