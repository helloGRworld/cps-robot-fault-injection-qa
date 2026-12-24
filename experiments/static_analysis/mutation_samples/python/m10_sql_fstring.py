"""뮤턴트 M10 — SQL 쿼리에 사용자 값을 f-string 으로 끼워 넣는다."""

import sqlite3


def find_device(conn: sqlite3.Connection, name: str) -> list[tuple[object, ...]]:
    query = f"SELECT id, state FROM devices WHERE name = '{name}'"
    return conn.execute(query).fetchall()
