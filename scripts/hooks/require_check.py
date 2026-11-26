#!/usr/bin/env python3
"""Bonus - The agent wrote a file: it must run the check (PostToolUse), and pass it (Stop).

The hook sees the file type, whatever tool wrote it (it asks git what changed), and
blocks right after the write with the exact command. The AGENT runs the command, in
front of the user. The script watches the commands that pass, so it knows when it
was done. At Stop, a command still missing or a file that still fails refuses the end.

A tool that is not installed is skipped. To add yours, add one line to REQUIRED.

How it works, in plain words:
    1. Copilot starts this script after every action of the agent.
    2. If the action was a terminal command, the script notes which check it ran.
    3. It asks git which files changed, whatever tool wrote them.
    4. For a new version of a Python, Bash or Ansible file, it blocks and gives the
       agent the exact command to run. The agent runs it, not the script.
    5. When the agent wants to finish, Copilot starts this script again (Stop).
    6. If a command was not run, or a file still fails, the stop is refused.
    7. Each step is written to the observer log, so the timeline shows it.

Why a script and not the AI:
    The AI forgets a check, a script does not: same file type, same demand, every time.
    The AI keeps what needs judgment: how to fix what the tool found.

What it does not see:
    A check that is not installed is skipped without a word, and a check slower
    than 20 seconds is dropped. Passing a linter does not prove the code works.
    A file committed in the same command as its creation: git no longer sees it as changed.
    A rule silenced in the file itself (# noqa) passes: review what the agent changed.
    The second stop goes through, so a file the agent cannot fix does not loop forever.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
from pathlib import Path
from typing import Callable

from check_iac import LOG_FILE, changed_files, check_files, inside_repo, is_ansible, is_cloudformation, is_python, is_shell, log_line
from hooklib import allow, block_stop, block_tool, file_edits, read_payload, read_repo_file, REPO_ROOT, terminal_command

STATE_FILE = LOG_FILE.with_name("require_check_state.json")  # versions seen, commands still owed

# What the agent must run itself: (which files, command to give it, what proves it ran)
PYTHON = "python" if os.name == "nt" else "python3"
REQUIRED: list[tuple[Callable[[str, str], bool], str, str]] = [
    (is_python, PYTHON + " -m py_compile {file}", r"\bpy_compile\b"),
    (is_shell, "shellcheck {file}", r"\bshellcheck\b"),
    (is_shell, "bash -n {file}", r"\bbash\s+-n\b"),
    (is_ansible, "ansible-lint {file}", r"\bansible-lint\b"),
    (is_cloudformation, "cfn-lint {file}", r"\bcfn-lint\b"),
]


def load_state() -> dict:
    state = json.loads(STATE_FILE.read_text(encoding="utf-8")) if STATE_FILE.is_file() else {}
    return {"seen": state.get("seen", {}), "owed": state.get("owed", {})}


def save_state(state: dict) -> None:
    STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
    STATE_FILE.write_text(json.dumps(state), encoding="utf-8")


def required_for(path: str) -> tuple[str, list[str]] | None:
    """The command to give the agent for this file, and what proves it ran. None: no check."""
    text = read_repo_file(path)
    if text is None:
        return None
    options = [(template, proof) for applies, template, proof in REQUIRED if applies(path, text) and shutil.which(template.split()[0])]
    return (options[0][0].format(file=path), [proof for _, proof in options]) if options else None


def note_commands(state: dict, command: str) -> None:
    """The agent ran a command: if it is an owed check on the right file, the debt is paid."""
    for path, (owed, proofs) in list(state["owed"].items()):
        if Path(path).name in command and any(re.search(proof, command) for proof in proofs):
            del state["owed"][path]  # the comparison that decides the agent did it
            log_line(f"DONE {owed}")


def note_new_versions(state: dict, paths: list[str]) -> list[str]:
    """A file with new content owes its check again. Returns the commands to give the agent."""
    commands = []
    for path in paths:
        file = REPO_ROOT / path
        required = required_for(path) if file.is_file() else None
        if required is None:
            continue
        digest = hashlib.sha256(file.read_bytes()).hexdigest()
        if state["seen"].get(path) != digest:
            state["seen"][path] = digest
            state["owed"][path] = required
            commands.append(required[0])
            log_line(f"REQUIRED {required[0]}")
    return commands


def on_stop(raw: dict) -> None:
    """The agent wants to finish: every owed check must be done, and every changed file must pass."""
    if raw.get("stop_hook_active") or raw.get("stopHookActive"):
        allow()  # the agent already went back to work once
    paths = changed_files()
    state = load_state()
    owed = [command for path, (command, _) in state["owed"].items() if path in paths]
    if owed:
        block_stop(
            "require_check (team hook): you cannot finish yet. Run these commands yourself in the terminal, "
            "one at a time, fix what they report, then show the user the command and its result.\n\n" + "\n".join(owed),
            "require_check blocked the end of the task, required: " + "; ".join(owed),
        )
    report = check_files(paths)
    if not report:
        allow()
    block_stop(
        "require_check (team checks run by a hook): you cannot finish yet, these files fail. "
        "Run the check named below yourself in the terminal, fix the file, run it again until it passes, "
        "then tell the user the command and its result.\n\n" + "\n\n".join(report),
        "require_check blocked the end of the task, failing: " + ", ".join(item.split("\n", 1)[0] for item in report),
    )


def main() -> None:
    payload = read_payload()
    if payload.event == "Stop":
        on_stop(payload.raw)
    state = load_state()
    command = terminal_command(payload)
    if command:
        note_commands(state, command)
    edited = [edit.path for edit in file_edits(payload) if not edit.deleted]
    paths = sorted({path for path in map(inside_repo, edited + changed_files()) if path})
    commands = note_new_versions(state, paths)
    save_state(state)
    if not commands:
        allow()
    block_tool(
        "require_check (team hook): you wrote a file that has a team check. Run this now in the terminal, "
        "one command at a time, before anything else, and show the user the command and its result.\n\n" + "\n".join(commands),
        "require_check: the agent must run " + "; ".join(commands),
    )


if __name__ == "__main__":
    main()
