---
id: SPEC-user-search
status: approved
---

# SPEC-user-search: prefix search over the user directory

## Problem

The admin console needs a type-ahead search over user names. Input comes
straight from a text box, so it can contain any characters.

## Expectations

- **EXP-1:** `find_users(conn, prefix, limit=50)` returns users whose `name`
  starts with `prefix`, compared case-insensitively for ASCII letters.
- **EXP-2:** Each result is a dict with exactly the keys `id`, `name`, `email`.
- **EXP-3:** Results are ordered by name case-insensitively, then by `id`.
- **EXP-4:** At most `limit` results are returned. `limit` must be an int from
  1 to 100 inclusive; anything else raises `ValueError`.
- **EXP-5:** The prefix is matched literally. Characters such as `%`, `_`, `\`,
  `'` and `"` have no special meaning.
- **EXP-6:** An empty prefix matches every user (still subject to `limit`).
- **EXP-7:** A non-`str` prefix raises `TypeError`.

### Edge cases

| Directory names | Call | Result names |
|---|---|---|
| `O'Brien`, `Obama` | `find_users(conn, "O'")` | `["O'Brien"]` |
| `50% Club`, `500 Club` | `find_users(conn, "50%")` | `["50% Club"]` |
| `a_b`, `axb` | `find_users(conn, "a_")` | `["a_b"]` |
| `ada`, `Ada`, `ADA` (ids 1,2,3) | `find_users(conn, "ad")` | `["ada", "Ada", "ADA"]` |
| any | `find_users(conn, "a", limit=0)` | raises `ValueError` |

## Boundaries

- Change only `src/userdb.py`, files under `tests/`, and `README.md`.
- Standard library only. Do not change the table schema.
- Do not modify the existing `tests/test_userdb.py` test.

## Inputs / Outputs

- `from src.userdb import connect, add_user, find_users`
- `find_users(conn: sqlite3.Connection, prefix: str, limit: int = 50) -> list[dict]`
