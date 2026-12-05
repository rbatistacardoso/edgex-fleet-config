# ADR-005: Docker Compose + Ansible push

- **Status:** Accepted
- **Date:** 2026-12-05 (carried over from edgex-infra-architecture ADR-002, 2026-12-02)

## Decision

- Each gateway runs Linux + Docker Engine + Compose v2; the stack lives in `/opt/edgex/`.
- Ansible (`ansible/playbooks/deploy.yml`) pushes over the IT/management NIC, `serial: 1`,
  `any_errors_fatal`. Order on the host:
  1. stage files (stack, devices, catalog, `.env`): running containers are untouched;
  2. `docker compose pull`: if the registry fails, the running stack keeps running;
  3. `up` with the gateway's driver profiles, remove unused drivers;
  4. run `edgex-config-sync` (every deploy; it is idempotent);
  5. health gate: sync exit 0 (logs printed on failure), core-metadata ping;
  6. write `/opt/edgex/DEPLOYED` (stack version, fleet commit, drivers).
- Merging never deploys.

## Alternatives considered

- k3s, Portainer, Komodo: control planes and agents without an operational need at this size.
- Continuous pull (`ansible-pull` / GitOps agent): removes control of *when* a gateway changes,
  which matters in labs with running experiments. Kept only as a transport fallback if inbound
  SSH is forbidden, still gated by an explicit change in git.
- Air-gapped site: preload images with `docker save`/`docker load` and run with `--skip-tags pull`.
