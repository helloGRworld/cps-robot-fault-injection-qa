"""M08 동적 테스트 — None 입력까지 확인하면 AttributeError 로 죽는다."""

from m08_none_guard import normalize_label


def test_normalize_label_strips_and_lowers() -> None:
    assert normalize_label(" Hi ") == "hi"


def test_normalize_label_handles_none() -> None:
    assert normalize_label(None) == ""
