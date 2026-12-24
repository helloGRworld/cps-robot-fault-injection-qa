"""M02 동적 테스트 — 현재값에서 이전값을 뺀 증가량을 기대한다."""

from m02_sign_flip import change


def test_change_is_current_minus_previous() -> None:
    assert change(10, 7) == 3
