"""뮤턴트 M04 — 사용하지 않는 지역 변수를 남겼다."""


def scaled_total(values: list[int], factor: int) -> int:
    unused_scale = factor * 2
    total = 0
    for value in values:
        total += value
    return total
