"""M05 동적 테스트 — 리스트를 넘기면 인덱싱은 런타임에서 통과한다."""

from m05_iterable_index import total_score


def test_total_score_reads_first_two() -> None:
    assert total_score([4, 5, 6]) == 9
