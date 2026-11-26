# Deployment

## Environments
- dev and prod. Inventories `inventory/dev.yml`, `inventory/prod.yml` live in the ops-playbooks repo, group `webservers`.

## How a change reaches an environment
- Roles are applied by a calling playbook; none exists in this repo.
- Calling playbook `site.yml` in the ops-playbooks repo, run by an Ops engineer from the ops admin host:
  `ansible-playbook -i inventory/<env>.yml site.yml`. No CI/CD pipeline yet.
- Collection dependencies are installed from `requirements.yml`.

## Checked after deployment
- `curl -fsS http://<host>/` returns 200 through nginx (port 80 to gunicorn 8080).
- Log locations: `/var/log/nginx/<app_name>.access.log` and `.error.log`.

## Rollback
- Re-run `site.yml` with the previous tag of the roles.
