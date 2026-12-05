# ADR-001: Two repositories, split by lifecycle

- **Status:** Accepted
- **Date:** 2026-12-05
- **Supersedes:** edgex-infra-architecture ADR-001

## Context

One team does three jobs: (1) develop device/app services, (2) configure and maintain devices
and device profiles, (3) deploy to the plant and monitor it. The previous split was justified by
access control between two teams, which does not exist here. What does exist is two very
different lifecycles: code changes monthly and needs tests and releases; plant configuration
changes daily and needs speed and an audit trail of what changed on the plant.

## Decision

| Repository | Job | Output |
| :--- | :--- | :--- |
| `edgex-platform` | develop | a release `X.Y.Z`: custom images + the edge stack (`stack/`) |
| `edgex-fleet-config` | configure, deploy, monitor | the state of the plant |

- `edgex-platform` owns everything that defines *what a gateway is*: drivers, `config-sync`,
  the production compose topology, and the contract configuration must follow (`config-sync validate`).
- `edgex-fleet-config` owns *what each gateway does*: profile catalog, devices, which release the
  fleet runs, and how/when it is deployed.
- The only links between them are image tags and the imported stack release (`stacks/<version>/`).
- No separate documentation repository: ADRs live next to what they decide (the former
  `edgex-infra-architecture` drifted from the code within days).

## Alternatives considered

- **Monorepo:** one MR could carry driver + profile + device. Rejected: it mixes a monthly code
  cadence with a daily plant cadence and loses the fleet history as the plant's change log.
  Acceptable fallback if the team shrinks to 1–2 people; the rest of these ADRs would still hold.
- **One repository per driver:** only when a driver is reused by other teams.

## Consequences

- A new device model never needs a software release (ADR-002).
- A new protocol needs both: a platform release, then fleet configuration.
