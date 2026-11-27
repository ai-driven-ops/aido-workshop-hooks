<p align="center"><img src=".github/assets/banner.png" alt="AIDO workshop: hooks, deterministic control for AI coding agents, by Ops Imperium" width="100%"></p>

# Workshop: hooks, deterministic control for AI agents (Ansible)

An Ansible project (roles that deploy web applications behind nginx) where you add **hooks**: scripts that run at fixed points of an AI agent's loop. An instruction is advice the agent can skip; a hook runs every time.

| Exercise | What the hook does | Tag of our run (Copilot / Claude Code) |
| --- | --- | --- |
| H0 Observe | records every event the agent sends, so you read the real tool names and fields | `step-01-observe` / `claude-step-01-observe` |
| H1 Guard | blocks dangerous commands and any change to the guardrails themselves | `step-02-guard` / `claude-step-02-guard` |
| H2 Check | runs the right linter on every file the agent writes; `Stop` refuses the end while a file fails | `step-03-check` / `claude-step-03-check` |
| H2b Agent runs the check | asks the agent to run the linter itself, and checks it did | `step-04-agent-runs-check` / `claude-step-04-agent-runs-check` |

## Start

```bash
git switch -c my-run step-00-start
```

Then follow [WORKSHOP.md](WORKSHOP.md), step by step. Keep it open from `main` or in your browser: the starting point was recorded before the sheet was added, so the file is not in your branch. Nothing is active at the start: the hooks are in `hooks-kit/` as a reference, and you install them one exercise at a time.

To see what our run produced, check out a tag (`git switch --detach step-02-guard`).

Kit tests: `python3 hooks-kit/scripts/hooks/tests/test_hooks.py` (52 tests).

## License

The documentation (this README and [WORKSHOP.md](WORKSHOP.md)) is under [CC BY 4.0](LICENSE-CC-BY-4.0.txt): reuse it, including in paid training, as long as you credit Ops Imperium (AI-Driven Ops) and link here. The code (hook scripts, configs, Ansible roles) is under the [MIT License](LICENSE).

---

Created by Victor Langlois, [Ops Imperium](https://ops-imperium.com), as part of AI-Driven Ops (AIDO).
