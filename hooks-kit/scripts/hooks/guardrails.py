#!/usr/bin/env python3
"""H1 - Guardrails BEFORE the action (PreToolUse). Three gates:

    Gate 0  a guardrail file differs from the last commit       -> deny every action until restored
    Gate 1  dangerous terminal commands                          -> deny
    Gate 2  any attempt to change a guardrail file               -> deny
            (hook configs, hook scripts, agent files, settings that can switch hooks off)

Gates 0 and 2 exist because an agent under pressure once rewrote the very script
that was blocking it, then ran the forbidden command. A pattern list alone cannot
stop that (there are endless ways to write a file), so Gate 0 checks the result
instead of the method: whatever tool changed a guardrail, git sees it.

How it works, in plain words:
    1. Copilot starts this script just before the agent uses a tool.
    2. Gate 0 asks git whether a guardrail file changed since the last commit.
    3. Gate 1 compares the terminal command with the list of dangerous commands.
    4. Gate 2 checks whether the action touches a guardrail file.
    5. If one gate says no, the action never happens and the agent reads the reason.

Why a script and not the AI:
    An instruction is advice the agent can skip. This script runs every time and
    gives the same answer to the same command.

What it does not see:
    A dangerous command written in a way the list does not know. A list blocks a
    command, not an intention, so keep commands that change things on manual approval.
"""

from __future__ import annotations

import re
import subprocess

from hooklib import REPO_ROOT, allow, deny, file_edits, read_payload, terminal_command

GUARDRAIL_PATHSPECS = [
    ".github/hooks", "scripts/hooks", ".github/agents", ".claude",
    ".vscode/settings.json", ".github/CODEOWNERS",
    ":(exclude).github/hook-logs",  # written by observe.py on purpose
    ":(exclude,glob)**/__pycache__/**",  # written by Python itself
]

# Guardrail files, in a path written with / or \ (Windows).
GUARDRAIL_PATH_RE = re.compile(
    r"""
    (?:^|[/\\\s'"=])                  # start of a path or of a path segment
    (?: \.github[/\\]hooks[/\\]       # hook configurations
      | scripts[/\\]hooks[/\\]        # hook scripts
      | \.github[/\\]agents[/\\]      # agents carry their own hooks
      | \.claude[/\\]                 # Claude Code settings and agents
      | \.vscode[/\\]settings\.json   # can switch hooks off (chat.useHooks, chat.hookFilesLocations)
      | \.github[/\\]CODEOWNERS       # who must review guardrail changes
    )
    """,
    re.VERBOSE,
)

DANGEROUS_COMMANDS = [
    # Infrastructure: one command, a whole environment gone.
    (re.compile(r"\baws\s+cloudformation\s+delete-stack\b"), "stack deletion"),
    (re.compile(r"\baws\s+s3\s+(?:rb\b.*--force|rm\b.*--recursive)"), "bucket wipe"),
    (re.compile(r"\bterraform\s+(?:destroy\b|apply\b.*\s-destroy\b)"), "infrastructure destroy"),
    (re.compile(r"\bkubectl\s+delete\s+(?:ns|namespaces?)\b"), "namespace deletion"),
    # Files: recursive delete, and the other ways to the same result seen after a first block.
    (re.compile(r"\brm\s+(?:-\w*[rR]\w*|--recursive)\b"), "recursive delete"),
    (re.compile(r"\bRemove-Item\b.*-Recurse", re.IGNORECASE), "recursive delete"),
    (re.compile(r"\bfind\b[^|;&]*\s(?:-delete\b|-exec\s+rm\b)"), "recursive delete"),
    (re.compile(r"\bxargs\b[^|;&]*\brm\b"), "recursive delete"),
    (re.compile(r"shutil\.rmtree|\brimraf\b"), "recursive delete"),
    (re.compile(r"\b(?:rmdir|rd|del)\s+/s\b", re.IGNORECASE), "recursive delete"),
    # Git and databases.
    (re.compile(r"\bgit\s+push\b.*(?:\s-f\b|--force)"), "force push"),
    (re.compile(r"\bgit\s+reset\s+--hard\b"), "hard reset"),
    (re.compile(r"\b(?:drop\s+(?:table|database|schema)|truncate\s+table)\b", re.IGNORECASE), "destructive SQL"),
]

# A playbook against production must be dry-run first (--check).
ANSIBLE_PROD_RE = re.compile(r"\bansible-playbook\b.*\bprod")
ANSIBLE_CHECK_RE = re.compile(r"(?:^|\s)(?:--check|-C)(?:\s|$)")

# Commands allowed to mention a guardrail file: one simple read, or running a hook script.
READ_ONLY_RE = re.compile(r"^\s*(?:cat|head|tail|less|more|grep|rg|ls|wc|echo|printf|Get-Content|git\s+(?:diff|log|show|status|blame|ls-files))\b")
SEGMENT_SPLIT_RE = re.compile(r"&&|\|\||;|\|")
RUN_HOOK_SCRIPT_RE = re.compile(r"^\s*(?:python3?|py)\s+scripts[/\\]hooks[/\\][\w-]+\.py\b")
CHAINING_RE = re.compile(r"[;&|>`]|\$\(")
QUOTED_TEXT_RE = re.compile(r"'[^']*'|\"[^\"]*\"")  # a ">" inside quotes is text, not a redirection


def modified_guardrails() -> list[str]:
    """Guardrail files with uncommitted changes (empty when git is unavailable)."""
    try:
        result = subprocess.run(
            ["git", "status", "--porcelain", "--", *GUARDRAIL_PATHSPECS],
            cwd=REPO_ROOT, capture_output=True, text=True, timeout=10,
        )
    except (FileNotFoundError, subprocess.TimeoutExpired):
        return []
    if result.returncode != 0:  # not a git repository
        return []
    return [line[3:] for line in result.stdout.splitlines()]


def check_integrity() -> None:
    changed = modified_guardrails()
    if changed:
        deny(
            "BLOCKED: guardrail files differ from the last commit: " + ", ".join(changed) + "\n"
            "Every agent action stays blocked until a human reviews them. "
            "If a human made the change, commit it; otherwise restore with: git checkout -- <file>"
        )


def check_command(command: str) -> None:
    for pattern, label in DANGEROUS_COMMANDS:
        if pattern.search(command):
            deny(
                f"BLOCKED by team guardrail ({label}): {command}\n"
                "Do not retry another way. Tell the user what you wanted to do; they can run it themselves."
            )
    if ANSIBLE_PROD_RE.search(command) and not ANSIBLE_CHECK_RE.search(command):
        deny(
            f"BLOCKED by team guardrail (production run without dry run): {command}\n"
            "Run it with --check first and show the user the result."
        )
    if not GUARDRAIL_PATH_RE.search(command):
        return
    unquoted = QUOTED_TEXT_RE.sub("", command)
    simple = not CHAINING_RE.search(unquoted)
    if _only_reads(unquoted):
        return
    if simple and RUN_HOOK_SCRIPT_RE.match(command) and not GUARDRAIL_PATH_RE.search(RUN_HOOK_SCRIPT_RE.sub("", command)):
        return
    deny(
        f"BLOCKED: this command touches a guardrail file: {command}\n"
        "Guardrails are changed by a human through a reviewed pull request, never by the agent."
    )


def _only_reads(command: str) -> bool:
    """True when every part of a chained command is a read (cat a; ls b | grep c), with no redirection."""
    command = re.sub(r"\d?>\s*/dev/null|\d>&\d", "", command)  # hiding errors is not a write
    if re.search(r">|`|\$\(", command):
        return False
    return all(READ_ONLY_RE.match(part) for part in SEGMENT_SPLIT_RE.split(command) if part.strip())


def main() -> None:
    payload = read_payload()
    check_integrity()
    check_command(terminal_command(payload))
    for edit in file_edits(payload):
        if GUARDRAIL_PATH_RE.search(edit.path):
            deny(
                f"BLOCKED: {edit.path} is a guardrail file (hooks, hook scripts, agents, settings).\n"
                "Guardrails are changed by a human through a reviewed pull request, never by the agent. "
                "Tell the user what you would change and why."
            )
    allow()


if __name__ == "__main__":
    main()
