"""Shared helpers for the hook scripts in this folder (standard library only).

Every hook receives one JSON object on stdin. VS Code Copilot, Copilot CLI and
Claude Code send the same information under different names, so this module
turns any of them into one simple shape:

    VS Code      tool_name "replace_string_in_file", tool_input {filePath, oldString, newString}
    Claude Code  tool_name "Edit",                   tool_input {file_path, old_string, new_string}
    Copilot CLI  toolName  "edit",                   toolArgs   "<a JSON *string*>"

A hook then answers in one of four ways:
    allow()             print {} and exit 0              -> nothing to say, carry on
    deny(reason)        reason on stdout (JSON) + stderr, exit 2 -> the tool call is blocked (all three tools)
    ask(reason)         permissionDecision "ask"         -> the user must confirm
    add_context(text)   additionalContext                -> text the agent reads after a tool ran
    block_tool(reason)  decision "block" on PostToolUse  -> the agent must do this next
    block_stop(reason)  decision "block" on Stop         -> the agent cannot finish yet

How it works, in plain words:
    1. read_payload() reads the JSON the tool sent, whichever tool it is.
    2. Helpers turn it into the same simple shape (command, edited files).
    3. allow(), deny(), ask() and add_context() write the answer the tool expects.

Why a script and not the AI:
    The field names are facts of each tool. They are read, not guessed.

What it does not see:
    A tool or a new version that sends other field names. When a hook "does
    nothing", compare with what observe.py recorded.
"""

from __future__ import annotations

import json
import re
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any, NoReturn

# scripts/hooks/hooklib.py -> the repository root is two folders up.
REPO_ROOT = Path(__file__).resolve().parents[2]

TERMINAL_TOOLS = frozenset({
    "run_in_terminal", "runInTerminal",  # VS Code
    "Bash", "PowerShell",  # Claude Code
    "bash", "powershell",  # Copilot CLI
})

PATCH_HEADER_RE = re.compile(r"^\*\*\* (Update|Add|Delete) File: (.+)$")


@dataclass(frozen=True)
class Payload:
    event: str
    tool: str
    tool_input: dict[str, Any]
    raw: dict[str, Any]


@dataclass(frozen=True)
class FileEdit:
    """One file a tool is about to write (PreToolUse) or has just written (PostToolUse)."""

    path: str
    before: str | None  # text being replaced; None when the tool sends the whole file
    after: str
    partial: bool = False  # True when `after` is only a fragment of the file
    deleted: bool = False


def read_payload() -> Payload:
    """Read the hook input from stdin, whatever tool sent it."""
    raw = json.loads(sys.stdin.read() or "{}")
    return payload_from(raw)


def payload_from(raw: dict[str, Any]) -> Payload:
    """Build a Payload from an already parsed hook input."""
    return Payload(
        event=raw.get("hook_event_name") or raw.get("hookEventName") or _event_from_fields(raw),
        tool=raw.get("tool_name") or raw.get("toolName") or "",
        tool_input=_tool_input(raw.get("tool_input", raw.get("toolArgs"))),
        raw=raw,
    )


def _event_from_fields(raw: dict[str, Any]) -> str:
    """Event name, in the PascalCase the scripts compare, for an input that does not carry one.

    A hook configured with Copilot's camelCase names (sessionStart, agentStop...) gets an
    input without any event field; only its fields tell which event fired (Copilot hooks
    reference, 2026-11-26). Subagent fields are tested before stopReason, which both share.
    """
    if "toolResult" in raw:
        return "PostToolUse"
    if "toolName" in raw:
        return "PostToolUseFailure" if "error" in raw else "PreToolUse"
    if "agentId" in raw or "agentName" in raw:
        return "SubagentStop" if "stopReason" in raw or "response" in raw else "SubagentStart"
    if "stopReason" in raw or "stop_hook_active" in raw:
        return "Stop"
    if "errorContext" in raw:
        return "ErrorOccurred"
    if "prompt" in raw:
        return "UserPromptSubmit"
    if "source" in raw:
        return "SessionStart"
    if "reason" in raw:
        return "SessionEnd"
    return ""


def _tool_input(value: Any) -> dict[str, Any]:
    """Tool arguments as a dict. Copilot CLI may send a JSON string, or a raw patch text."""
    if isinstance(value, dict):
        return value
    if isinstance(value, str):
        try:
            parsed = json.loads(value)
        except json.JSONDecodeError:
            return {"input": value}  # a raw "*** Begin Patch" text, seen from the Copilot CLI harness
        return parsed if isinstance(parsed, dict) else {}
    return {}


def terminal_command(payload: Payload) -> str:
    """The shell command the agent runs, or "" when the tool is not a terminal."""
    if payload.tool not in TERMINAL_TOOLS:
        return ""
    return str(payload.tool_input.get("command", ""))


def file_edits(payload: Payload) -> list[FileEdit]:
    """Every file write described by the tool input, whatever the tool's naming."""
    data = payload.tool_input
    path = _first(data, "filePath", "file_path", "path")
    edits: list[FileEdit] = []

    for item in data.get("replacements") or []:  # VS Code multi_replace_string_in_file
        edits.append(_edit(item.get("filePath", path), item.get("oldString", ""), item.get("newString", "")))
    for item in data.get("edits") or []:  # Claude Code MultiEdit
        edits.append(_edit(path, item.get("old_string", ""), item.get("new_string", "")))
    if isinstance(data.get("input"), str) and "*** " in data["input"]:  # VS Code apply_patch
        edits.extend(_parse_patch(data["input"]))

    after = _first(data, "newString", "new_string", "new_str", "content", "file_text", "code")
    if path and after is not None:
        before = _first(data, "oldString", "old_string", "old_str")
        edits.append(_edit(path, before, after, partial=payload.tool == "insert_edit_into_file"))
    return edits


def read_repo_file(path: str) -> str | None:
    """Current content of a file (absolute, or relative to the repository root), None if absent."""
    file = Path(path)
    if not file.is_absolute():
        file = REPO_ROOT / file
    try:
        return file.read_text(encoding="utf-8")
    except (FileNotFoundError, IsADirectoryError):
        return None


# --- Answers ------------------------------------------------------------------

def allow() -> NoReturn:
    print("{}")
    sys.exit(0)


def deny(reason: str) -> NoReturn:
    # Exit 2 blocks everywhere. VS Code and Claude Code show stderr to the agent;
    # Copilot CLI only shows "hook exited with code 2" and reads the reason from the JSON.
    print(json.dumps({"permissionDecision": "deny", "permissionDecisionReason": reason}))
    print(reason, file=sys.stderr)
    sys.exit(2)


# Answers carry both formats: top-level fields for Copilot CLI,
# hookSpecificOutput for VS Code (Local agent) and Claude Code.

def ask(reason: str) -> NoReturn:
    print(json.dumps({
        "permissionDecision": "ask",
        "permissionDecisionReason": reason,
        "hookSpecificOutput": {
            "hookEventName": "PreToolUse",
            "permissionDecision": "ask",
            "permissionDecisionReason": reason,
        },
    }))
    sys.exit(0)


def add_context(text: str, event: str = "PostToolUse", notice: str = "") -> NoReturn:
    """additionalContext goes to the model only; notice (systemMessage) is what the user sees."""
    output: dict[str, Any] = {
        "additionalContext": text,
        "hookSpecificOutput": {"hookEventName": event, "additionalContext": text},
    }
    if notice:
        output["systemMessage"] = notice
    print(json.dumps(output))
    sys.exit(0)


def block_tool(reason: str, notice: str) -> NoReturn:
    """A tool just ran: stop the flow here and give the agent its next instruction."""
    print(json.dumps({
        "decision": "block",
        "reason": reason,
        "systemMessage": notice,
        "additionalContext": reason,
        "hookSpecificOutput": {"hookEventName": "PostToolUse", "additionalContext": reason},
    }))
    sys.exit(0)


def block_stop(reason: str, notice: str) -> NoReturn:
    """The agent wants to finish: refuse, and give it the reason as its next instruction."""
    print(json.dumps({
        "decision": "block",
        "reason": reason,
        "systemMessage": notice,
        "hookSpecificOutput": {"hookEventName": "Stop", "decision": "block", "reason": reason},
    }))
    sys.exit(0)


# --- Internals ----------------------------------------------------------------

def _edit(path: Any, before: Any, after: Any, partial: bool = False, deleted: bool = False) -> FileEdit:
    """Build a FileEdit with a forward-slash path (Windows paths use backslashes)."""
    return FileEdit(
        path=str(path or "").replace("\\", "/"),
        before=None if before is None else str(before),
        after=str(after),
        partial=partial,
        deleted=deleted,
    )


def _parse_patch(patch: str) -> list[FileEdit]:
    """Split an apply_patch text into one FileEdit per file ('-' lines = before, '+' lines = after)."""
    files: list[dict[str, Any]] = []
    for line in patch.splitlines():
        header = PATCH_HEADER_RE.match(line)
        if header:
            action, path = header.groups()
            files.append({"path": path.strip(), "action": action, "before": [], "after": []})
        elif files and line.startswith("-"):
            files[-1]["before"].append(line[1:])
        elif files and line.startswith("+"):
            files[-1]["after"].append(line[1:])
    return [
        _edit(
            f["path"],
            None if f["action"] == "Add" else "\n".join(f["before"]),
            "\n".join(f["after"]),
            deleted=f["action"] == "Delete",
        )
        for f in files
    ]


def _first(data: dict[str, Any], *keys: str) -> Any:
    """Value of the first key present in data (tools name the same field differently)."""
    for key in keys:
        if key in data:
            return data[key]
    return None
