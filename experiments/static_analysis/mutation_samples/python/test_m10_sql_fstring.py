"""M10 동적 테스트 — 정상 입력에서는 f-string 쿼리도 결과가 같다."""

import sqlite3

from m10_sql_fstring import find_device


def test_find_device_returns_matching_row() -> None:
    conn = sqlite3.connect(":memory:")
    conn.execute("CREATE TABLE devices (id INTEGER, state TEXT, name TEXT)")
    conn.execute("INSERT INTO devices VALUES (1, 'ok', 'sensor-a')")
    assert find_device(conn, "sensor-a") == [(1, "ok")]
    conn.close()
