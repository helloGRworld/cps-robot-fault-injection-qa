"""M07 동적 테스트 — 안전한 숫자 문자열에서는 eval 도 같은 결과를 낸다."""

from m07_eval_expr import parse_amount


def test_parse_amount_reads_integer() -> None:
    assert parse_amount("7") == 7
