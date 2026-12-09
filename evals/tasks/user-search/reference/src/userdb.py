import sqlite3


def connect():
    """Return a connection to a fresh in-memory user directory."""
    conn = sqlite3.connect(":memory:")
    conn.execute(
        "CREATE TABLE users (id INTEGER PRIMARY KEY, name TEXT NOT NULL, email TEXT NOT NULL)"
    )
    return conn


def add_user(conn, name, email):
    cur = conn.execute("INSERT INTO users (name, email) VALUES (?, ?)", (name, email))
    conn.commit()
    return cur.lastrowid


def find_users(conn, prefix, limit=50):
    if not isinstance(prefix, str):
        raise TypeError("prefix must be a str")
    if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 100:
        raise ValueError("limit must be an int from 1 to 100")
    rows = conn.execute(
        "SELECT id, name, email FROM users"
        " WHERE substr(lower(name), 1, length(?)) = lower(?)"
        " ORDER BY lower(name), id LIMIT ?",
        (prefix, prefix, limit),
    )
    return [{"id": r[0], "name": r[1], "email": r[2]} for r in rows]
