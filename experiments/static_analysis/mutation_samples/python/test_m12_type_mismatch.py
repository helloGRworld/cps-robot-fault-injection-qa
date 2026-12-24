"""M12 동적 테스트 — 호출하면 TypeError 로 죽는다."""

from m12_type_mismatch import add_ints


def test_add_ints_sums_two_numbers() -> None:
    assert add_ints(1, 2) == 3
