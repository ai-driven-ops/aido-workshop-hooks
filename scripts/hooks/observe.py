#!/usr/bin/env python3
"""H0 - Observe: record the raw input of every hook event, untouched.

Docs lag behind releases and tool names change; the raw input never lies.
Each event is appended as one JSON line to .github/hook-logs/observe.jsonl.

Usage:
    python3 scripts/hooks/observe.py              as a hook (reads stdin)
    python3 scripts/hooks/observe.py --timeline   print the recorded session as a timeline

How it works, in plain words:
    1. The agent is about to do something, or has just done it. Copilot starts this script.
    2. The script reads the JSON Copilot sends on its input.
    3. It adds that JSON, unchanged, as one new line of the log file.
    4. With --timeline, it reads the log back and prints one line per event.

Why a script and not the AI:
    The same event always gives the same line, at no cost. The AI cannot report
    on itself: it does not see the events around its own actions.

What it does not see:
    Anything the agent does outside its tools, and any event not listed in
    observe.json. The log can hold secrets (commands, file content): keep it out of git.
"""

from __future__ import annotations

import json
import sys
from datetime import datetime, timezone

from hooklib import REPO_ROOT, Payload, allow, file_edits, payload_from, read_payload, terminal_command

LOG_FILE = REPO_ROOT / ".github" / "hook-logs" / "observe.jsonl"


def record(payload: Payload) -> None:
    LOG_FILE.parent.mkdir(parents=True, exist_ok=True)
    entry = {
        "at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "event": payload.event,
        "tool": payload.tool,
        "input": payload.raw,
    }
    with LOG_FILE.open("a", encoding="utf-8") as log:
        log.write(json.dumps(entry, ensure_ascii=False) + "\n")


def print_timeline() -> None:
    """One line per event: time, event, tool, and the command or files it touched."""
    if not LOG_FILE.is_file():
        print(f"No log yet: {LOG_FILE}")
        return
    for line in LOG_FILE.read_text(encoding="utf-8").splitlines():
        entry = json.loads(line)
        raw = entry["input"]
        payload = payload_from(raw)
        detail = (
            terminal_command(payload)
            or ", ".join(edit.path for edit in file_edits(payload))
            or raw.get("prompt", "")
        )
        print(f"{entry['at'][11:19]}  {entry['event']:<16} {entry['tool']:<28} {str(detail)[:90]}")


def main() -> None:
    if "--timeline" in sys.argv:
        print_timeline()
        return
    record(read_payload())
    allow()


if __name__ == "__main__":
    main()
