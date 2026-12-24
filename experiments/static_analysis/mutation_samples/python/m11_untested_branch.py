"""뮤턴트 M11 — 테스트가 닿지 않는 경계를 <= 0 으로 바꿨다."""


def apply_discount(price: int, code: str) -> int:
    if code == "SALE":
        return price - price * 10 // 100
    if price <= 0:
        raise ValueError("price must be positive")
    return price
