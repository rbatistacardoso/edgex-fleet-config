# ADR-004: One folder per gateway, no per-gateway overrides

- **Status:** Accepted
- **Date:** 2026-12-05

## Context

A gateway's identity was spread over `inventory.ini` (`site_rel_path`), `host_vars.yml`
(`site_dir`, repeating the path) and a nested `sites/<plant>/<area>/<ipc>/` tree. Moving an IPC
meant editing three places. Every gateway also ran every driver.

## Decision

- `gateways/<id>/` holds exactly `gateway.yml` and `devices.yaml`. Folder name = gateway id =
  Ansible hostname. The Ansible inventory is generated from these files (`ansible/inventory.py`).
- `gateway.yml`: `mgmt_ip`, `topic_root`, optional `ot_networks`, `description`.
- Drivers are **derived**, not chosen: the gateway runs the compose profiles named by the
  `serviceName`s in its `devices.yaml`; drivers no longer used are removed on deploy.
- No per-gateway compose overrides or version pins (lint rejects any other file in the folder).
  Every gateway runs the fleet's stack version (ADR-003).

## Consequences

- CI checks fleet-wide invariants: unique management IPs, unique topic roots, plant-wide unique
  device names, device IPs inside `ot_networks`, services shipped by the fleet's stack.
- Location (plant/area) is expressed only through `topic_root`.
