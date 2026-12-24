"""뮤턴트 M01 — 합계 루프의 경계를 하나 줄였다(off-by-one)."""


def sum_values(values: list[int]) -> int:
    total = 0
    for index in range(len(values) - 1):
        total += values[index]
    return total
