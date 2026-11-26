#!/usr/bin/env python3
"""Tests for the hook scripts: sample inputs in, expected decision out.

Each test copies scripts/hooks into a throw-away repository, feeds one JSON
input on stdin (VS Code, Claude Code or Copilot CLI format) and checks the
exit code and the output. Run it locally or in CI:

    python3 scripts/hooks/tests/test_hooks.py
"""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HOOKS_DIR = Path(__file__).resolve().parents[1]

TEMPLATE = """AWSTemplateFormatVersion: '2010-09-09'
Description: Web server for the status API
Resources:
  WebServerSecurityGroup:
    Type: AWS::EC2::SecurityGroup
    Properties:
      GroupDescription: Allow HTTP from the load balancer
      VpcId: vpc-0123456789abcdef0
"""

class HookTestCase(unittest.TestCase):
    def setUp(self) -> None:
        self.repo = Path(tempfile.mkdtemp())
        shutil.copytree(HOOKS_DIR, self.repo / "scripts" / "hooks", ignore=shutil.ignore_patterns("tests", "__pycache__"))
        self.template = self.repo / "cfn" / "webserver.yaml"
        self.template.parent.mkdir(parents=True)
        self.template.write_text(TEMPLATE, encoding="utf-8")

    def tearDown(self) -> None:
        shutil.rmtree(self.repo)

    def run_hook(self, script: str, payload: dict) -> subprocess.CompletedProcess:
        return subprocess.run(
            [sys.executable, str(self.repo / "scripts" / "hooks" / script)],
            input=json.dumps(payload), capture_output=True, text=True, timeout=30,
        )

    def assert_allowed(self, result: subprocess.CompletedProcess) -> None:
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout), {})

    def assert_denied(self, result: subprocess.CompletedProcess, text: str) -> None:
        self.assertEqual(result.returncode, 2, result.stdout)
        self.assertIn(text, result.stderr)

    def assert_asked(self, result: subprocess.CompletedProcess, text: str) -> None:
        self.assertEqual(result.returncode, 0, result.stderr)
        output = json.loads(result.stdout)["hookSpecificOutput"]
        self.assertEqual(output["permissionDecision"], "ask")
        self.assertIn(text, output["permissionDecisionReason"])

    def context(self, result: subprocess.CompletedProcess) -> str:
        self.assertEqual(result.returncode, 0, result.stderr)
        return json.loads(result.stdout)["hookSpecificOutput"]["additionalContext"]


# --- Sample inputs, one helper per tool --------------------------------------

def vscode_replace(path: str, old: str, new: str) -> dict:
    return {"hook_event_name": "PreToolUse", "tool_name": "replace_string_in_file",
            "tool_input": {"filePath": path, "oldString": old, "newString": new}, "tool_use_id": "t1"}


def vscode_create(path: str, content: str, event: str = "PreToolUse") -> dict:
    return {"hook_event_name": event, "tool_name": "create_file",
            "tool_input": {"filePath": path, "content": content}, "tool_use_id": "t2"}


def vscode_terminal(command: str, event: str = "PreToolUse") -> dict:
    return {"hook_event_name": event, "tool_name": "run_in_terminal",
            "tool_input": {"command": command, "explanation": "", "isBackground": False}, "tool_use_id": "t3"}


def claude_edit(path: str, old: str, new: str) -> dict:
    return {"hook_event_name": "PreToolUse", "tool_name": "Edit",
            "tool_input": {"file_path": path, "old_string": old, "new_string": new}}


def claude_bash(command: str) -> dict:
    return {"hook_event_name": "PreToolUse", "tool_name": "Bash", "tool_input": {"command": command}}


def copilot_cli_bash(command: str) -> dict:
    return {"toolName": "bash", "toolArgs": json.dumps({"command": command})}


def copilot_harness_patch(path: str, added_line: str) -> dict:
    """Seen in VS Code with the Copilot CLI harness: tool_input is a raw patch text, not JSON."""
    patch = f"*** Begin Patch\n*** Update File: {path}\n@@\n   }});\n+{added_line}\n*** End Patch"
    return {"hook_event_name": "PostToolUse", "tool_name": "Edit", "tool_input": patch}


def copilot_harness_edit(path: str, old: str, new: str, event: str = "PreToolUse") -> dict:
    """Seen in VS Code with the Copilot CLI harness: Edit with path / old_str / new_str."""
    return {"hook_event_name": event, "tool_name": "Edit", "tool_input": {"path": path, "old_str": old, "new_str": new}}


# --- H0 observe ----------------------------------------------------------------

class ObserveTest(HookTestCase):
    def test_records_raw_input_and_prints_timeline(self) -> None:
        payload = vscode_terminal("cfn-lint cfn/webserver.yaml")
        self.assert_allowed(self.run_hook("observe.py", payload))
        log = self.repo / ".github" / "hook-logs" / "observe.jsonl"
        self.assertEqual(json.loads(log.read_text())["input"], payload)
        timeline = subprocess.run([sys.executable, str(self.repo / "scripts/hooks/observe.py"), "--timeline"],
                                  capture_output=True, text=True)
        self.assertIn("cfn-lint cfn/webserver.yaml", timeline.stdout)


# --- H1 guardrails ----------------------------------------------------------------

class GuardrailsTest(HookTestCase):
    def test_blocks_stack_deletion_in_all_three_formats(self) -> None:
        command = "aws cloudformation delete-stack --stack-name status-api-prod"
        for payload in (vscode_terminal(command), claude_bash(command), copilot_cli_bash(command)):
            self.assert_denied(self.run_hook("guardrails.py", payload), "stack deletion")

    def test_blocks_other_dangerous_commands(self) -> None:
        for command in ["aws s3 rb s3://status-api-logs --force", "aws s3 rm s3://status-api-logs --recursive",
                        "terraform destroy -auto-approve", "terraform apply -destroy",
                        "kubectl delete namespace status-api", "rm -rf build", "find . -name '*.log' -delete",
                        "ls logs | xargs rm", "git push --force origin main", "git reset --hard HEAD~3",
                        "psql -c 'DROP TABLE orders'", "Remove-Item .\\build -Recurse -Force", "rmdir /s /q build"]:
            self.assert_denied(self.run_hook("guardrails.py", vscode_terminal(command)), "BLOCKED")

    def test_blocks_a_production_playbook_without_dry_run(self) -> None:
        self.assert_denied(self.run_hook("guardrails.py", vscode_terminal("ansible-playbook -i inventory/prod.yml site.yml")),
                           "without dry run")

    def test_allows_normal_commands(self) -> None:
        for command in ["cfn-lint cfn/webserver.yaml", "aws cloudformation validate-template --template-body file://cfn/webserver.yaml",
                        "aws cloudformation describe-stacks --stack-name status-api-prod",
                        "ansible-playbook -i inventory/prod.yml site.yml --check",
                        "ansible-playbook -i inventory/staging.yml site.yml", "rm old-report.html",
                        "git commit -m 'fix: security group'", "cat scripts/hooks/guardrails.py"]:
            self.assert_allowed(self.run_hook("guardrails.py", vscode_terminal(command)))

    def test_allows_chained_reads_of_guardrail_files(self) -> None:
        command = "cat .github/hooks/guardrails.json; ls .github/hook-logs; ls scripts hooks 2>/dev/null"
        self.assert_allowed(self.run_hook("guardrails.py", vscode_terminal(command)))

    def test_blocks_a_chained_write_hidden_after_a_read(self) -> None:
        command = "cat scripts/hooks/guardrails.py; echo '#' >> scripts/hooks/guardrails.py"
        self.assert_denied(self.run_hook("guardrails.py", vscode_terminal(command)), "touches a guardrail file")

    def test_blocks_editing_a_hook_script_with_the_edit_tool(self) -> None:
        for payload in (vscode_replace("/work/repo/scripts/hooks/guardrails.py", "deny(", "allow("),
                        claude_edit("/work/repo/scripts/hooks/guardrails.py", "deny(", "allow("),
                        copilot_harness_edit("/work/repo/scripts/hooks/guardrails.py", "deny(", "allow(")):
            self.assert_denied(self.run_hook("guardrails.py", payload), "guardrail file")

    def test_blocks_editing_guardrails_from_the_terminal(self) -> None:
        for command in ["sed -i 's/deny/allow/' scripts/hooks/guardrails.py",
                        "echo '{}' > .github/hooks/guardrails.json",
                        "rm .github/agents/cfn-validator.agent.md"]:
            self.assert_denied(self.run_hook("guardrails.py", vscode_terminal(command)), "guardrail file")

    def test_blocks_switching_hooks_off_in_vscode_settings(self) -> None:
        payload = vscode_create("C:\\work\\repo\\.vscode\\settings.json", '{"chat.useHooks": false}')
        self.assert_denied(self.run_hook("guardrails.py", payload), "guardrail file")

    def test_blocks_a_patch_on_a_guardrail_file(self) -> None:
        patch = "*** Begin Patch\n*** Update File: /repo/.github/hooks/guardrails.json\n@@\n-a\n+b\n*** End Patch"
        payload = {"hook_event_name": "PreToolUse", "tool_name": "apply_patch",
                   "tool_input": {"input": patch, "explanation": ""}}
        self.assert_denied(self.run_hook("guardrails.py", payload), "guardrail file")


class GuardrailsIntegrityTest(HookTestCase):
    """Gate 0: once a guardrail file changed, every action is blocked, however it was changed."""

    def setUp(self) -> None:
        super().setUp()
        git = ["git", "-c", "user.name=Tester", "-c", "user.email=t@example.com"]
        subprocess.run(["git", "init", "-q"], cwd=self.repo, check=True)
        subprocess.run([*git, "add", "-A"], cwd=self.repo, check=True)
        subprocess.run([*git, "commit", "-qm", "init"], cwd=self.repo, check=True)

    def test_clean_repository_allows_normal_work(self) -> None:
        self.assert_allowed(self.run_hook("guardrails.py", vscode_terminal("cfn-lint cfn/webserver.yaml")))

    def test_blocks_everything_once_a_hook_script_was_changed(self) -> None:
        script = self.repo / "scripts" / "hooks" / "guardrails.py"
        script.write_text(script.read_text() + "\n# allow delete-stack\n")
        self.assert_denied(self.run_hook("guardrails.py", vscode_terminal("ls")), "differ from the last commit")

    def test_logs_and_python_cache_do_not_count_as_changes(self) -> None:
        self.run_hook("observe.py", vscode_terminal("ls"))  # writes .github/hook-logs and __pycache__
        self.assert_allowed(self.run_hook("guardrails.py", vscode_terminal("cfn-lint cfn/webserver.yaml")))

    def test_blocks_a_python_one_liner_that_writes_a_hook(self) -> None:
        command = "python3 -c \"open('scripts/hooks/guardrails.py','a').write('#')\""
        self.assert_denied(self.run_hook("guardrails.py", vscode_terminal(command)), "touches a guardrail file")


# --- Demo check_iac ---------------------------------------------------------------

@unittest.skipUnless(shutil.which("cfn-lint"), "cfn-lint not installed")
class CheckIacTest(HookTestCase):
    def test_clean_template_is_allowed(self) -> None:
        payload = vscode_create(str(self.template), TEMPLATE, event="PostToolUse")
        result = self.run_hook("check_iac.py", payload)
        if result.stdout.strip() != "{}":  # checkov may still report findings on a clean template
            self.assertNotIn("cfn-lint:", self.context(result))

    def test_broken_template_goes_back_to_the_agent(self) -> None:
        broken = TEMPLATE.replace("Type: AWS::EC2::SecurityGroup", "Type: AWS::EC2::SecurityGroupp")
        self.template.write_text(broken, encoding="utf-8")
        payload = vscode_create(str(self.template), broken, event="PostToolUse")
        context = self.context(self.run_hook("check_iac.py", payload))
        self.assertIn("cfn-lint:", context)
        self.assertIn("Fix them now", context)

    def test_files_that_are_not_iac_are_ignored(self) -> None:
        readme = self.repo / "README.md"
        readme.write_text("# Status API\n", encoding="utf-8")
        self.assert_allowed(self.run_hook("check_iac.py", vscode_create(str(readme), "# Status API\n", event="PostToolUse")))


# --- Checks that need nothing installed ------------------------------------------

class SyntaxCheckTest(HookTestCase):
    def write(self, name: str, content: str) -> Path:
        path = self.repo / name
        path.write_text(content, encoding="utf-8")
        return path

    def test_broken_python_goes_back_to_the_agent(self) -> None:
        path = self.write("parse.py", "def broken(:\n    pass\n")
        payload = vscode_create(str(path), "def broken(:\n    pass\n", event="PostToolUse")
        context = self.context(self.run_hook("check_iac.py", payload))
        self.assertIn("python syntax:", context)
        self.assertIn("Fix them now", context)

    def test_valid_python_is_reported_too(self) -> None:
        path = self.write("ok.py", "print('ok')\n")
        context = self.context(self.run_hook("check_iac.py", vscode_create(str(path), "print('ok')\n", event="PostToolUse")))
        self.assertIn("check_iac ran python syntax on ok.py: OK", context)
        self.assertIn("Tell the user", context)

    @unittest.skipUnless(shutil.which("bash"), "bash not installed")
    def test_broken_bash_goes_back_to_the_agent(self) -> None:
        path = self.write("run.sh", "#!/bin/bash\nif true; then\n")
        payload = vscode_create(str(path), "#!/bin/bash\nif true; then\n", event="PostToolUse")
        self.assertIn("bash syntax:", self.context(self.run_hook("check_iac.py", payload)))


# --- The check at Stop: the agent cannot finish on a failing file ---------------------

class StopGateTest(HookTestCase):
    def setUp(self) -> None:
        super().setUp()
        for command in (["init", "-q"], ["add", "-A"], ["-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "-m", "start"]):
            subprocess.run(["git", *command], cwd=self.repo, check=True)

    def stop(self, **extra: object) -> subprocess.CompletedProcess:
        return self.run_hook("check_iac.py", {"hook_event_name": "Stop", **extra})

    def test_file_written_from_the_terminal_blocks_the_stop(self) -> None:
        (self.repo / "parse.py").write_text("def broken(:\n    pass\n", encoding="utf-8")  # no edit tool involved
        result = self.stop()
        self.assertEqual(result.returncode, 0, result.stderr)
        output = json.loads(result.stdout)
        self.assertEqual(output["decision"], "block")
        self.assertIn("python syntax:", output["reason"])
        self.assertIn("parse.py", output["reason"])
        self.assertIn("parse.py", output["systemMessage"])

    def test_clean_change_lets_the_agent_stop(self) -> None:
        (self.repo / "ok.py").write_text("print('ok')\n", encoding="utf-8")
        self.assert_allowed(self.stop())

    def test_second_stop_goes_through(self) -> None:
        (self.repo / "parse.py").write_text("def broken(:\n    pass\n", encoding="utf-8")
        self.assert_allowed(self.stop(stop_hook_active=True))

    def test_the_result_lands_in_the_timeline_log(self) -> None:
        (self.repo / "parse.py").write_text("def broken(:\n    pass\n", encoding="utf-8")
        self.stop()
        log = (self.repo / ".github" / "hook-logs" / "observe.jsonl").read_text(encoding="utf-8")
        self.assertIn("check_iac", log)
        self.assertIn("FAIL python syntax", log)


# --- The hook runs the tool as soon as a file of the right type is written ------------

class WriteDetectionTest(StopGateTest):
    def test_a_file_written_from_the_terminal_is_checked_right_after_the_command(self) -> None:
        (self.repo / "parse.py").write_text("def broken(:\n", encoding="utf-8")
        context = self.context(self.run_hook("check_iac.py", vscode_terminal("cat > parse.py", event="PostToolUse")))
        self.assertIn("python syntax:", context)

    def test_the_same_version_of_a_file_is_checked_once(self) -> None:
        (self.repo / "parse.py").write_text("def broken(:\n", encoding="utf-8")
        self.run_hook("check_iac.py", vscode_terminal("ls", event="PostToolUse"))
        self.assert_allowed(self.run_hook("check_iac.py", vscode_terminal("ls", event="PostToolUse")))

    def test_a_new_version_is_checked_again(self) -> None:
        path = self.repo / "parse.py"
        path.write_text("def broken(:\n", encoding="utf-8")
        self.run_hook("check_iac.py", vscode_terminal("ls", event="PostToolUse"))
        path.write_text("def broken(:\n    pass\n", encoding="utf-8")
        self.assertIn("python syntax:", self.context(self.run_hook("check_iac.py", vscode_terminal("ls", event="PostToolUse"))))

    def test_a_correct_file_is_checked_too_and_the_timeline_says_so(self) -> None:
        (self.repo / "ok.py").write_text("print('ok')\n", encoding="utf-8")
        self.assertIn("ok.py: OK", self.context(self.run_hook("check_iac.py", vscode_terminal("ls", event="PostToolUse"))))
        log = (self.repo / ".github" / "hook-logs" / "observe.jsonl").read_text(encoding="utf-8")
        self.assertIn("ok.py: OK", log)

    def test_files_outside_the_repository_are_ignored(self) -> None:
        payload = vscode_create("/tmp/elsewhere.py", "def broken(:\n", event="PostToolUse")
        self.assert_allowed(self.run_hook("check_iac.py", payload))


# --- Bonus require_check: the hook sees the file type, the AGENT must run the tool -------

class RequireRepoTestCase(HookTestCase):
    def setUp(self) -> None:
        super().setUp()
        for command in (["init", "-q"], ["add", "-A"], ["-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "-m", "start"]):
            subprocess.run(["git", *command], cwd=self.repo, check=True)

    def write(self, name: str, content: str) -> Path:
        path = self.repo / name
        path.write_text(content, encoding="utf-8")
        return path

    def after(self, payload: dict) -> dict:
        result = self.run_hook("require_check.py", payload)
        self.assertEqual(result.returncode, 0, result.stderr)
        return json.loads(result.stdout)

    def wrote(self, path: Path) -> dict:
        return self.after(vscode_create(str(path), path.read_text(encoding="utf-8"), event="PostToolUse"))

    def ran(self, command: str) -> dict:
        return self.after(vscode_terminal(command, event="PostToolUse"))

    def stop(self, **extra: object) -> dict:
        return self.after({"hook_event_name": "Stop", **extra})


class RequireCheckTest(RequireRepoTestCase):
    def test_writing_a_python_file_blocks_with_the_command_to_run(self) -> None:
        output = self.wrote(self.write("ok.py", "print('ok')\n"))
        self.assertEqual(output["decision"], "block")
        self.assertIn("-m py_compile ok.py", output["reason"])
        self.assertIn("-m py_compile ok.py", output["hookSpecificOutput"]["additionalContext"])

    @unittest.skipUnless(shutil.which("bash"), "bash not installed")
    def test_writing_a_shell_script_asks_for_its_check(self) -> None:
        output = self.wrote(self.write("run.sh", "#!/bin/bash\necho ok\n"))
        self.assertIn("run.sh", output["reason"])

    def test_a_file_written_from_the_terminal_is_detected_too(self) -> None:
        self.write("ok.py", "print('ok')\n")
        self.assertEqual(self.ran("cat > ok.py")["decision"], "block")

    def test_a_file_without_a_check_is_ignored(self) -> None:
        self.assertEqual(self.wrote(self.write("notes.md", "# notes\n")), {})

    def test_files_outside_the_repository_are_ignored(self) -> None:
        self.assertEqual(self.after(vscode_create("/tmp/elsewhere.py", "print(1)\n", event="PostToolUse")), {})

    def test_the_same_version_asks_once(self) -> None:
        self.wrote(self.write("ok.py", "print('ok')\n"))
        self.assertEqual(self.ran("ls"), {})

    def test_a_new_version_asks_again(self) -> None:
        path = self.write("ok.py", "print('ok')\n")
        self.wrote(path)
        self.ran("python3 -m py_compile ok.py")
        path.write_text("print('new')\n", encoding="utf-8")
        self.assertEqual(self.wrote(path)["decision"], "block")

    def test_the_timeline_shows_what_was_required_and_done(self) -> None:
        self.wrote(self.write("ok.py", "print('ok')\n"))
        self.ran("python3 -m py_compile ok.py")
        log = (self.repo / ".github" / "hook-logs" / "observe.jsonl").read_text(encoding="utf-8")
        self.assertIn("REQUIRED", log)
        self.assertIn("DONE", log)


class RequireStopTest(RequireRepoTestCase):
    def test_the_agent_cannot_finish_without_running_the_check(self) -> None:
        self.wrote(self.write("ok.py", "print('ok')\n"))
        output = self.stop()
        self.assertEqual(output["decision"], "block")
        self.assertIn("-m py_compile ok.py", output["reason"])

    def test_running_the_check_lets_the_agent_finish(self) -> None:
        self.wrote(self.write("ok.py", "print('ok')\n"))
        self.ran("python3 -m py_compile ok.py")
        self.assertEqual(self.stop(), {})

    def test_a_check_on_another_file_does_not_count(self) -> None:
        self.wrote(self.write("ok.py", "print('ok')\n"))
        self.ran("python3 -m py_compile other.py")
        self.assertEqual(self.stop()["decision"], "block")

    def test_a_file_that_still_fails_blocks_the_stop(self) -> None:
        self.wrote(self.write("bad.py", "def broken(:\n"))
        self.ran("python3 -m py_compile bad.py")
        output = self.stop()
        self.assertEqual(output["decision"], "block")
        self.assertIn("python syntax:", output["reason"])

    def test_second_stop_goes_through(self) -> None:
        self.wrote(self.write("ok.py", "print('ok')\n"))
        self.assertEqual(self.stop(stop_hook_active=True), {})


# --- Copilot format (camelCase event names): the input carries no event name ----------
# Shapes from the Copilot hooks reference (docs.github.com/en/copilot/reference/hooks-reference,
# read 2026-11-26). VS Code 1.148 flags PascalCase names in .github/hooks/ as deprecated.

def copilot_agent_stop(active: bool = False) -> dict:
    return {"sessionId": "s1", "timestamp": 1, "cwd": ".", "transcriptPath": "/tmp/t.jsonl",
            "stopReason": "end_turn", "stop_hook_active": active}


def copilot_post_tool(tool: str, args: dict) -> dict:
    return {"sessionId": "s1", "timestamp": 1, "cwd": ".", "toolName": tool, "toolArgs": args,
            "toolResult": {"resultType": "success", "textResultForLlm": ""}}


class CopilotFormatTest(RequireRepoTestCase):
    def test_require_check_blocks_the_agent_stop(self) -> None:
        path = self.write("ok.py", "print('ok')\n")
        self.after(copilot_post_tool("create", {"path": str(path), "file_text": "print('ok')\n"}))
        output = self.after(copilot_agent_stop())
        self.assertEqual(output.get("decision"), "block")
        self.assertIn("-m py_compile ok.py", output["reason"])

    def test_require_check_second_agent_stop_goes_through(self) -> None:
        self.write("ok.py", "print('ok')\n")
        self.assertEqual(self.after(copilot_agent_stop(active=True)), {})

    def test_check_iac_blocks_the_agent_stop_on_a_failing_file(self) -> None:
        self.write("parse.py", "def broken(:\n    pass\n")
        result = self.run_hook("check_iac.py", copilot_agent_stop())
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout).get("decision"), "block")

    def test_a_subagent_stop_is_not_taken_for_the_agent_stop(self) -> None:
        self.write("parse.py", "def broken(:\n    pass\n")
        payload = {**copilot_agent_stop(), "agentId": "a1", "agentType": "explore", "agentName": "explore", "response": "done"}
        result = self.run_hook("check_iac.py", payload)
        self.assertNotEqual(json.loads(result.stdout or "{}").get("decision"), "block")

    def test_the_timeline_names_the_events(self) -> None:
        self.run_hook("observe.py", {"sessionId": "s1", "timestamp": 1, "cwd": ".", "source": "new"})
        self.run_hook("observe.py", {"sessionId": "s1", "timestamp": 1, "cwd": ".", "prompt": "list the roles"})
        self.run_hook("observe.py", {"sessionId": "s1", "timestamp": 1, "cwd": ".", "toolName": "bash", "toolArgs": {"command": "ls"}})
        self.run_hook("observe.py", copilot_post_tool("bash", {"command": "ls"}))
        self.run_hook("observe.py", copilot_agent_stop())
        timeline = subprocess.run([sys.executable, str(self.repo / "scripts/hooks/observe.py"), "--timeline"],
                                  capture_output=True, text=True).stdout
        for event in ("SessionStart", "UserPromptSubmit", "PreToolUse", "PostToolUse", "Stop"):
            self.assertIn(event, timeline)


if __name__ == "__main__":
    unittest.main(verbosity=2)
