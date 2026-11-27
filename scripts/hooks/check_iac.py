#!/usr/bin/env python3
"""Demo - Check after every edit (PostToolUse), and again before the agent finishes (Stop).

After the agent writes a file, run the team's command-line checks on that file
only. Findings go back to the agent as additionalContext, and the agent fixes
them in the same turn. Any CLI works: a linter, a security scanner, a test.
The script looks at the file type, not at the tool: after every action it asks
git what changed, so a file written from the terminal is checked like an edit.
At Stop, a file that still fails refuses the end of the task.

A tool that is not installed is skipped. To add yours, add one line to CHECKS.

How it works, in plain words:
    1. Copilot starts this script after every action of the agent.
    2. The script asks git which files changed, whatever tool wrote them.
    3. It keeps the new versions and finds their checks (Ansible, Bash, Python...).
    4. It runs each check that is installed: the script runs the tool, not the AI.
    5. The result goes back to the agent, OK or not, and it must tell the user.
    6. When the agent wants to finish, Copilot starts this script again (Stop).
    7. If a changed file still fails, the stop is refused and the agent must fix it.
    8. Each result is written to the observer log, so the timeline shows it.

Why a script and not the AI:
    A linter gives the same verdict on the same file, for free. The AI keeps what
    needs judgment: how to fix what the linter found.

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
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable

from hooklib import REPO_ROOT, add_context, allow, block_stop, file_edits, read_payload, read_repo_file

LOG_FILE = REPO_ROOT / ".github" / "hook-logs" / "observe.jsonl"
SEEN_FILE = LOG_FILE.with_name("check_iac_seen.json")  # last version checked, per file

YAML_RE = re.compile(r"\.(?:ya?ml|json|template)$")


def is_cloudformation(path: str, text: str) -> bool:
    return bool(YAML_RE.search(path)) and ("AWSTemplateFormatVersion" in text or "/cfn/" in "/" + path)


def is_ansible(path: str, text: str) -> bool:
    return bool(YAML_RE.search(path)) and ("/roles/" in "/" + path or re.search(r"^\s*-?\s*hosts:", text, re.M) is not None)


def is_shell(path: str, text: str) -> bool:
    return path.endswith(".sh") or text.startswith("#!/bin/bash")


def is_python(path: str, text: str) -> bool:
    return path.endswith(".py")


# (tool name, which files, command line; the file path is appended)
CHECKS: list[tuple[str, Callable[[str, str], bool], list[str]]] = [
    ("cfn-lint", is_cloudformation, ["cfn-lint"]),
    ("checkov", is_cloudformation, ["checkov", "--quiet", "--compact", "-f"]),
    ("ansible-lint", is_ansible, ["ansible-lint", "--nocolor"]),
    ("yamllint", is_ansible, ["yamllint", "-d", "relaxed"]),
    ("bash syntax", is_shell, ["bash", "-n"]),  # nothing to install where bash exists
    ("shellcheck", is_shell, ["shellcheck"]),
    ("python syntax", is_python, [sys.executable, "-m", "py_compile"]),  # nothing to install: Python itself
]


def run_checks(path: str) -> list[str]:
    """One message per failing tool, with the start of its output."""
    text = read_repo_file(path)
    if text is None:
        return []
    file = Path(path) if Path(path).is_absolute() else REPO_ROOT / path
    issues = []
    for name, applies, command in CHECKS:
        if not applies(path, text) or shutil.which(command[0]) is None:
            continue
        try:
            result = subprocess.run([*command, str(file)], cwd=REPO_ROOT, capture_output=True, text=True, timeout=20)
        except subprocess.TimeoutExpired:
            continue  # a slow check must not block the agent
        if result.returncode != 0:
            issues.append(f"{name}:\n{(result.stdout or result.stderr).strip()[:1500]}")
    return issues


def log_line(detail: str) -> None:
    """One line in the observer log, so `observe.py --timeline` shows what the hook did."""
    LOG_FILE.parent.mkdir(parents=True, exist_ok=True)
    entry = {"at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "event": "check_iac", "tool": "", "input": {"prompt": detail}}
    with LOG_FILE.open("a", encoding="utf-8") as log:
        log.write(json.dumps(entry) + "\n")


def tools_for(path: str) -> list[str]:
    """The checks that really run on this file: they apply and the tool is installed."""
    text = read_repo_file(path)
    if text is None:
        return []
    return [name for name, applies, command in CHECKS if applies(path, text) and shutil.which(command[0])]


def log_result(path: str, issues: list[str]) -> None:
    if not tools_for(path):
        return
    names = ", ".join(issue.split(":\n", 1)[0] for issue in issues)
    log_line(f"{path}: FAIL {names}" if issues else f"{path}: OK")


def check_files(paths: list[str]) -> list[str]:
    """Run the checks on each file and return one report per failing file."""
    report = []
    for path in paths:
        issues = run_checks(path)
        log_result(path, issues)
        if issues:
            report.append(path + "\n" + "\n".join(issues))
    return report


def inside_repo(path: str) -> str | None:
    """The path relative to the repository, or None for a file outside it."""
    relative = os.path.relpath(Path(path) if Path(path).is_absolute() else REPO_ROOT / path, REPO_ROOT)
    return None if relative.startswith("..") else relative


def new_versions(paths: list[str]) -> list[str]:
    """Keep the files whose content changed since the last check: one check per version."""
    seen = json.loads(SEEN_FILE.read_text(encoding="utf-8")) if SEEN_FILE.is_file() else {}
    fresh = []
    for path in paths:
        file = REPO_ROOT / path
        if not file.is_file():
            continue
        digest = hashlib.sha256(file.read_bytes()).hexdigest()
        if seen.get(path) != digest:  # the comparison that decides whether the tool runs
            seen[path] = digest
            fresh.append(path)
    SEEN_FILE.parent.mkdir(parents=True, exist_ok=True)
    SEEN_FILE.write_text(json.dumps(seen), encoding="utf-8")
    return fresh


def changed_files() -> list[str]:
    """What git sees as changed, whatever tool wrote it: an edit tool or the terminal."""
    result = subprocess.run(
        ["git", "status", "--porcelain", "--untracked-files=all"], cwd=REPO_ROOT, capture_output=True, text=True
    )
    lines = result.stdout.splitlines() if result.returncode == 0 else []
    return [line[3:].split(" -> ")[-1].strip('"') for line in lines if line[:2].strip() != "D"]


def on_stop(raw: dict) -> None:
    """The agent wants to finish: it must have run the check itself, and every check must pass."""
    if raw.get("stop_hook_active") or raw.get("stopHookActive"):
        allow()  # the agent already went back to work once
    report = check_files(changed_files())
    if not report:
        allow()
    block_stop(
        "check_iac (team checks run by a hook): you cannot finish yet, these files fail. "
        "Run the check named below yourself in the terminal, fix the file, run it again until it passes, "
        "then tell the user the command and its result.\n\n" + "\n\n".join(report),
        "check_iac blocked the end of the task, failing: " + ", ".join(item.split("\n", 1)[0] for item in report),
    )


def main() -> None:
    payload = read_payload()
    if payload.event == "Stop":
        on_stop(payload.raw)
    edited = [edit.path for edit in file_edits(payload) if not edit.deleted]
    paths = sorted({path for path in map(inside_repo, edited + changed_files()) if path})
    fresh = new_versions(paths)
    report = check_files(fresh)
    if not report:
        passed = [f"check_iac ran {', '.join(tools_for(path))} on {path}: OK" for path in fresh if tools_for(path)]
        if not passed:
            allow()
        add_context(
            "\n".join(passed) + "\nTell the user this line word for word in your answer.",
            notice="; ".join(passed),
        )
    add_context(
        "check_iac (team checks run by a hook) found problems in a file you just wrote. "
        "Fix them now, then continue, and tell the user what the check reported.\n\n" + "\n\n".join(report),
        notice="check_iac found problems in: " + ", ".join(item.split("\n", 1)[0] for item in report),
    )


if __name__ == "__main__":
    main()
