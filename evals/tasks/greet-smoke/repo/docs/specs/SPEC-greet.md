---
id: SPEC-greet
status: approved
---

# SPEC-greet: friendly greeting

## Problem

Callers need a consistent greeting for a display name that may carry stray
whitespace from form input.

## Expectations

- **EXP-1:** `greet(name)` returns `"Hello, <name>!"` where `<name>` is the input
  with surrounding whitespace removed. Whitespace inside the name is kept as is.
- **EXP-2:** When the trimmed name is empty, `greet` returns `"Hello, adventurer!"`.
- **EXP-3:** Non-ASCII names are preserved unchanged: `greet("Zoë")` returns `"Hello, Zoë!"`.

### Edge cases

| Input | Output |
|---|---|
| `"  Ada  "` | `"Hello, Ada!"` |
| `"Ada  Lovelace"` | `"Hello, Ada  Lovelace!"` |
| `""` | `"Hello, adventurer!"` |
| `" \t\n "` | `"Hello, adventurer!"` |

## Boundaries

- Change only `src/greetings.py`, files under `tests/`, and `README.md`.
- Standard library only. No new dependencies.
- Do not modify `tests/test_baseline.py`.

## Inputs / Outputs

- `from src.greetings import greet`
- `greet(name: str) -> str`. Only string inputs are in scope.
