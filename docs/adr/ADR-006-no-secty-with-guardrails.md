# ADR-006: `no-secty` with mandatory guardrails

- **Status:** Accepted
- **Date:** 2026-12-05 (carried over unchanged from edgex-infra-architecture ADR-004, 2026-12-02)

## Decision

EdgeX runs in `no-secty` mode on single-purpose dual-homed gateways, **only** with:

1. Host firewall drops forwarding between the OT and IT NICs (`DOCKER-USER` / `FORWARD`); SSH bound
   to the IT NIC; `docker` group restricted to admins.
2. Host ports bound to `127.0.0.1` only; postgres and the internal bus publish none
   (enforced by `tools/lint.py` on every imported stack).
3. TLS on the uplink to the plant broker.
4. Lab gateways run the same security mode as production.

Switch to EdgeX secure mode (OpenBao + API gateway) if any of these becomes true: remote API/UI
access, multi-user gateways, upstream writes to field devices, or an IEC 62443 requirement.

## Known gaps

- The deploy playbook only *checks* that some DROP rule exists. Applying the rules belongs to a
  host bootstrap playbook (not written yet).
- Current profiles declare `RW` resources (e.g. PLC `RunEnable`) and `core-command` is running:
  write capability exists without authentication. See ADR-009.
- Stack 2.0.0 exposes no broker credentials or client certificates in its interface yet.
