# ADR-003: One stack version for the whole fleet

- **Status:** Accepted
- **Date:** 2026-12-05

## Context

Two problems had to be solved together:

1. The production `compose.yaml` and config templates were shared files, while image versions
   were pinned separately. A compose change made for a new EdgeX version could reach a gateway
   still running old images and break it, through a "configuration only" deploy.
2. Staged rollout groups (canary / wave1 / wave2) were proposed to limit the blast radius of a
   new release. They add a concept, a file and a promotion procedure the team must operate, and
   allow the fleet to run several versions at once. The team chose simplicity.

## Decision

- `edgex-platform` releases the edge stack as one version: custom images tagged `X.Y.Z`, pinned
  upstream EdgeX images, `compose.yaml` and service config, described by `manifest.yaml`.
- The release is imported verbatim into `stacks/<version>/` with `tools/import_stack.py`.
  Stack folders are **write-once** (`tools/lint.py --base <ref>` fails on edits).
- `fleet.yml: stack_version` is the single version **every** gateway runs. There are no rollout
  groups and no per-gateway versions.
- Upgrade = import the release, change that line, merge, deploy.

## How the blast radius is still limited (without extra concepts)

- The release was already exercised in `edgex-platform` CI on the production topology with
  simulators (`make smoke`).
- The deploy runs `serial: 1` with `any_errors_fatal`: the first gateway that fails its health
  gate stops the run, and the rest stay on the previous version.
- Habit, not mechanism: after an upgrade, deploy a lab gateway first (`--limit lab-bench-01`),
  look at it, then deploy everything.

## Consequences

- Git always states one version for the fleet. Any deploy, even one made for a device change,
  brings that gateway to the fleet version. That is intended: git is the desired state.
- Between "changed `stack_version`" and "deployed everywhere", some gateways still run the
  previous version. `/opt/edgex/DEPLOYED` (and the heartbeat, ADR-008) shows which.
- Rollback = set `stack_version` back to the previous folder and deploy. Keep the previous stack
  folder until the new one is trusted (lint warns about other versions). EdgeX upgrades with
  database migrations need a `pg_dump` first; reverting images does not undo a schema migration.
- A device that needs a driver only present in a newer release waits for the fleet upgrade.
- Why vendored folders and not a package registry: the fleet repository then shows completely,
  and reviewably, what runs on the gateways; an upgrade MR shows the compose diff between
  releases; deploy needs no artifact store besides the image registry.

If the fleet grows to the point where one bad release in production is unacceptable even with
the safeguards above, reintroduce rollout groups then, with that incident as the reason.
