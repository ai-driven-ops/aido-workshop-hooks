---
applyTo: "**/*.yml,**/*.yaml"
description: Ansible conventions for roles and playbooks (FQCN, idempotence, handlers, variables, templates, check mode, security, naming)
---

# Ansible instructions

Apply these rules when generating or editing Ansible YAML. Each rule names the audit finding it prevents.

## FQCN compliance

- Always use fully qualified collection names: `ansible.builtin.*` for core modules, `ansible.posix.*` for POSIX modules (`ansible.posix.sysctl`, `ansible.posix.mount`, `ansible.posix.firewalld`). Never use bare names such as `apt:` or `template:`. Prevents: FQCN drift (all tasks were compliant, keep it so).
- Declare non-builtin collections in `requirements.yml` and `meta/main.yml`. Prevents: undeclared `ansible.posix` dependencies.

## Idempotence

- Use a dedicated module (`apt`, `user`, `file`, `systemd`, `template`) instead of `shell:`/`command:`. Prevents: non-idempotent shell tasks.
- If `command:`/`shell:` is unavoidable, add `creates:` or `removes:`. For read-only checks, set `changed_when: false` instead (L10, `nginx -t`) and add a comment explaining why no module exists.
- Do not add redundant `daemon_reload: true` on service tasks when a "Reload systemd" handler already covers it. Prevents: L3 (a reload on every run).
- Start dependent services only when their prerequisites exist, or document the ordering (for example, app code deployed by another role) in `meta/main.yml` or the README. Prevents: L1 (gunicorn start failing on an empty app directory).

## Handler patterns

- Every task that changes a unit file, a config template or a symlink must `notify` a handler. Never restart inline.
- Prefer `state: reloaded` over `restarted` for nginx and for any daemon that supports a graceful reload (gunicorn via `HUP`, with `ExecReload=/bin/kill -s HUP $MAINPID` in the unit). Prevents: L2 (needless gunicorn restarts).
- Validate configuration before the reload is delivered: place `- ansible.builtin.meta: flush_handlers` after the validation task, or set `force_handlers: true` in the playbook. Prevents: M1 (handlers lost after a failed `nginx -t`, so the reload is never delivered on the next run).
- Prefix handler names with the role name (`webserver : Reload nginx`). Prevents: L5 (name collisions).
- Use one module family in all handlers (`ansible.builtin.systemd_service` or `systemd`), not a mix of `service` and `systemd`. Prevents: L4.

## Variable hygiene

- Prefix every role variable with the role name (`webserver_*`).
- Declare every variable in `defaults/main.yml` with a descriptive comment. Add `meta/argument_specs.yml` with types, descriptions and choices, plus `ansible.builtin.assert` for ports and paths. Prevents: L8 (no input validation).
- Do not hard-code binaries, log paths, timeouts, modes or directory paths in tasks and templates. Expose them as variables (`webserver_gunicorn_bin`, `webserver_proxy_read_timeout`). Prevents: L7.

## Template usage

- Manage configuration files (nginx vhosts, systemd units) with `ansible.builtin.template` and `.j2` files that start with `# {{ ansible_managed }}`. Never use `lineinfile` or `blockinfile` for whole config files.
- Use `validate:` on `template` when the tool can check a standalone file (`sudoers`, `sshd_config`). For nginx vhost fragments, validate with a separate `nginx -t` task. Prevents: L10.
- Systemd units must include hardening directives: `NoNewPrivileges=true`, `PrivateTmp=true`, `ProtectSystem=strict`, `ProtectHome=true`, plus `ReadWritePaths=` as needed. Prevents: L6.

## Check and diff friendliness

- Every `command:`/`shell:` that only reads state must set `changed_when: false` and `check_mode: false`.
- Every file-changing task must work with `--check --diff`. Do not gate tasks on registered results of skipped commands.
- Add tags to tasks (`packages`, `config`, `service`) so partial runs work. Prevents: L9.

## Security

- Never write plaintext passwords or keys in tasks, defaults or templates. Use `ansible-vault` in the calling playbook and `no_log: true` on tasks that handle secrets.
- Never use `|| true` or `ignore_errors: true` to hide a validation failure.
- Directories holding secrets (env files) must be `0700`, or `0750` with `root:<app_group>`. Secret files must be `0600`, with an explicit `file:` task asserting the mode. Prevents: M3 (0755 directory, unmanaged env file).
- Do not use `EnvironmentFile=-` for required secrets. Use the plain form so a missing file fails loudly.
- Provide TLS for nginx vhosts exposed beyond a lab: a 443 server block, an HTTP to HTTPS redirect, and `server_tokens off`. Make it configurable with `<role>_tls_*` variables. Prevents: M2 (plain HTTP only).

## Task naming

- Every task and handler needs a `name:` in the form verb + object, capitalised, with no trailing period (`Deploy nginx vhost`, `Enable and start nginx service`).
- Names describe the intent, not the module (`Create application user`, not `user task`).
