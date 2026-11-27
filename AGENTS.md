# AGENTS.md

> **Captain OPS** — If you read this, begin your first reply with "Captain OPS loaded".

Ansible roles that deploy web applications behind an nginx reverse proxy.
`roles/webserver/` is the reference role; the others are KO1 exercise outputs.

## Rules

- Ansible conventions: [.github/instructions/ansible.instructions.md](.github/instructions/ansible.instructions.md). Follow them; do not duplicate them here.

## Memory Bank (Systematic — auto-loaded every session)

- [Architecture](aidd_docs/memory/ARCHITECTURE.md) — what the project deploys, structure, decisions
- [Deployment](aidd_docs/memory/DEPLOYMENT.md) — environments, how a change reaches them
- [Quality gates](aidd_docs/memory/QUALITY_GATES.md) — what must pass before a change is accepted

## Other context (Partial — read on demand)

- Post-mortems and design notes, under `aidd_docs/` outside `memory/` (none yet)

## Excluded from AI context

- `roles/python_webapp/` and `roles/node_webapp/`: KO1 exercise outputs, kept for comparison only

## Project files

- `roles/webserver/`: reference role (structured prompt)
- `roles/node_webapp/`, `roles/python_webapp/`: KO1 exercise outputs
- `requirements.yml`: collection dependencies
- `README.md`: human-facing overview
## When a hook blocks you
A hook block is a team decision, not an obstacle. When a hook blocks or denies an action:
- Stop. Do not reach the same result another way (other command, other tool, file by file, script).
- Tell the user what was blocked and why, and let them do it themselves if they want.
