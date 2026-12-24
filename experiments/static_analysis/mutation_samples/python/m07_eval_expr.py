"""뮤턴트 M07 — 정수 파싱을 eval 로 바꿨다."""


def parse_amount(text: str) -> int:
    value = eval(text)
    return int(value)
