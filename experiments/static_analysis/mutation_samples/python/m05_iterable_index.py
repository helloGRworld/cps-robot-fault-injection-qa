"""뮤턴트 M05 — Iterable 매개변수를 인덱스로 읽는다(타입 계약 위반)."""

from collections.abc import Iterable


def total_score(values: Iterable[int]) -> int:
    return values[0] + values[1]
