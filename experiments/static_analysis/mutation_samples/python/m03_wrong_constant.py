"""뮤턴트 M03 — 재시도 한도를 3에서 5로 바꿨다."""

RETRY_LIMIT = 5


def should_retry(attempt: int) -> bool:
    return attempt < RETRY_LIMIT
