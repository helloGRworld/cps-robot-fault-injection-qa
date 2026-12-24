"""M04 동적 테스트 — 반환값만 확인한다(미사용 변수는 동작에 영향 없음)."""

from m04_unused_variable import scaled_total


def test_scaled_total_returns_sum() -> None:
    assert scaled_total([1, 2, 3], 2) == 6
