# edgex-fleet-config

Declarative production topology, rollout rings, Ansible playbooks, and per-gateway physical configurations for the EdgeX Foundry v4 dual-homed IoT gateway fleet.

## Structure

- `compose.yaml` — Single production EdgeX v4 stack combining official EdgeX images with pinned custom images (`device-ethernetip`, `device-ascii-stream`, `edgex-config-sync`) and untouched upstream `device-modbus`.
- `group_vars/` — Rollout-ring version pins (`canary.yml`, `wave1.yml`, `wave2.yml`) and fleet defaults (`all.yml`).
- `sites/` — Per-gateway physical identity (`devices.yaml` and `host_vars.yml` for `lab-canary` and production areas).
- `templates/` — Jinja2 templates for `.env` and `app-mqtt-export.yaml` (hierarchical MQTT topics + Store-and-Forward).
- `ansible/` — Inventory and `deploy.yml` playbook (`serial: 1`, dual-homed `ip_forward=0` check, and `edgex-config-sync` health gate).
- `scripts/lint_fleet.py` — CI guardrail enforcing `127.0.0.1:` port binding, zero cross-repo path coupling, and valid site/ring YAML.

## Validation

Run the CI guardrail linter before merging changes:
```bash
python3 scripts/lint_fleet.py
```

Deploy to a rollout ring:
```bash
ansible-playbook -i ansible/inventory.ini ansible/playbooks/deploy.yml --limit canary
```
