# Architecture

## What is deployed
- A Flask app served by gunicorn (systemd unit), behind an nginx reverse proxy.
- gunicorn binds 127.0.0.1:8080 (default), nginx listens on port 80 (default) and proxies to it.
- Host firewall: ufw allow rule on the listen port only; ufw is never enabled by the role.
## Structure
- Repo contains Ansible roles only (`roles/`), plus `requirements.yml` (collection `community.general`).
- Reference role: `roles/webserver/` (tasks, handlers, defaults, meta, 2 templates:
  nginx vhost, systemd unit).
- No playbook, inventory or ansible.cfg in the repo.

## Target environment
- Debian 12 (bookworm) and Ubuntu 22.04 (jammy), per `meta/main.yml`; Ansible 2.14 minimum.
- Packages installed via apt: nginx, python3, python3-venv, python3-flask, gunicorn, ufw.

## Key decisions
- Team standard: every Python web app listens on 127.0.0.1:8080 (gunicorn), behind nginx on port 80.
- A new app role starts from `roles/webserver/` (same layout, same defaults, port 8080).
- Runs as an unprivileged system user/group named after the app (default `flaskapp`).
- App code lives in `/opt/<app_name>`, deployed by another role/pipeline (not this repo).
- Secrets come from an optional root-owned env file `/etc/<app_name>/env`, provisioned
  by the calling playbook with ansible-vault.
- Default nginx site is removed by default.
- Current state: HTTP only (no TLS block in the vhost).

- The app team deploys the Flask code into `/opt/<app_name>` (outside this repo).
- TLS required before prod exposure (backlog); HTTP only in dev.
- `roles/python_webapp/` and `roles/node_webapp/` are KO1 exercise outputs: never deployed.
