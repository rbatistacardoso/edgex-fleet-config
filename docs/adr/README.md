# Architecture Decision Records — edgex-fleet

Decisions about how the plant is configured, deployed and operated. Decisions about the
edge stack itself (topology, images, config-sync) live in `edgex-platform/docs/adr/`.

These replace the ADRs of the former `edgex-infra-architecture` repository (2026-12-02).

| ID | Title | Status |
| :--- | :--- | :--- |
| [ADR-001](ADR-001-two-repos-by-lifecycle.md) | Two repositories, split by lifecycle | Accepted |
| [ADR-002](ADR-002-profiles-are-fleet-config.md) | Device profiles are fleet configuration | Accepted |
| [ADR-003](ADR-003-one-stack-version.md) | One stack version for the whole fleet | Accepted |
| [ADR-004](ADR-004-gateway-single-source.md) | One folder per gateway, no per-gateway overrides | Accepted |
| [ADR-005](ADR-005-compose-and-ansible.md) | Docker Compose + Ansible push | Accepted |
| [ADR-006](ADR-006-no-secty-with-guardrails.md) | `no-secty` with mandatory guardrails | Accepted |
| [ADR-007](ADR-007-deploy-from-ci.md) | Deploy from the CI pipeline, one environment per gateway | Proposed |
| [ADR-008](ADR-008-monitoring.md) | Monitor data freshness and a host heartbeat | Proposed |
| [ADR-009](ADR-009-lean-edge-stack.md) | Leaner edge stack and explicit buffering policy | Proposed |
