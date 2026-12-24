"""뮤턴트 M08 — None 가드를 지운 라벨 정규화."""


def normalize_label(label: str | None) -> str:
    return label.strip().lower()
