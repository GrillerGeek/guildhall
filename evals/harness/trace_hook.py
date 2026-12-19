#!/usr/bin/env python3
"""Eval-only hook: append each hook event to $GUILDEVAL_TRACE as one JSON line.

Registered for PreToolUse (every tool), SubagentStart and SubagentStop through
the run's --settings file. It never prints, never decides and always exits 0,
so it cannot change what the run does. Large string inputs (file contents,
long prompts) are truncated with their original length kept.
"""
import json
import os
import sys
import time

LIMIT = 4000


def trim(value):
    if isinstance(value, str) and len(value) > LIMIT:
        return {"_truncated": value[:LIMIT], "_length": len(value)}
    if isinstance(value, dict):
        return {k: trim(v) for k, v in value.items()}
    if isinstance(value, list):
        return [trim(v) for v in value[:200]]
    return value


def main():
    target = os.environ.get("GUILDEVAL_TRACE")
    if not target:
        return
    try:
        event = json.load(sys.stdin)
    except Exception:
        return
    event.pop("tool_response", None)
    event["_ts"] = time.time()
    with open(target, "a", encoding="utf-8") as fh:
        fh.write(json.dumps(trim(event), ensure_ascii=False) + "\n")


if __name__ == "__main__":
    try:
        main()
    except Exception:
        pass
    sys.exit(0)
