# Quality gates

No CI yet: the gates below are run by hand before every merge.

## Commands
- Blocking: `ansible-lint roles/` (production profile) must report 0 errors.
- Advisory: `yamllint roles/`.
- Dry run on dev: `ansible-playbook -i inventory/dev.yml site.yml --check --diff`.

## Before running the gates
- `ansible-galaxy collection install -r requirements.yml`

## Acceptance
- A second Ops engineer reviews every merge request.
- Blocking: any ansible-lint error, any CRITICAL or HIGH finding.
