"""M11 동적 테스트 — 0 경계를 확인하지 않으므로 뮤턴트가 생존한다."""

import pytest

from m11_untested_branch import apply_discount


def test_sale_code_applies_ten_percent_off() -> None:
    assert apply_discount(1000, "SALE") == 900


def test_regular_price_is_unchanged() -> None:
    assert apply_discount(500, "NONE") == 500


def test_negative_price_is_rejected() -> None:
    with pytest.raises(ValueError):
        apply_discount(-100, "NONE")
