# ADR-002: Device profiles are fleet configuration

- **Status:** Accepted
- **Date:** 2026-12-05
- **Supersedes:** the "profiles baked into the config-sync image" part of edgex-infra-architecture ADR-003

## Context

With upstream `device-modbus`, a new meter model is a YAML register map and nothing else.
Baking `profiles/` into the `edgex-config-sync` image turned the most frequent plant change into a
software release (platform MR → image tag → fleet upgrade), and shipped every profile to every
gateway. The meaning of profile *attributes* (`primaryTable`, `tagName`, `readRegex`), however, is
defined by driver code.

## Decision

- The catalog lives in `profiles/<protocol>/*.yaml` in this repository.
- `edgex-config-sync` is a generic tool. Profiles and `devices.yaml` are mounted read-only.
- Each gateway receives the whole catalog, but `config-sync` uploads **only the profiles its
  devices reference**. A catalog edit therefore reaches a gateway only when that gateway is
  deployed *and* uses the profile.
- The contract is owned by code: `edgex-config-sync validate` (from the fleet's release) checks
  profile structure, references and per-driver attributes. CI runs it per gateway
  (`tools/lint.py --validator`). `config-sync` also validates before touching core-metadata, so an
  invalid configuration fails the deploy and changes nothing on the gateway.
- **Incompatible profile changes create a new profile name** (e.g. `PM5560-v2`); devices move over
  one gateway at a time. Compatible fixes edit the profile in place.

## Consequences

- New device model: one fleet MR, minutes, no release.
- `dev/profiles/` in `edgex-platform` are test fixtures for the simulators, not the catalog.
- Known follow-up: the MQTT topic still contains `{profilename}`, so a `-v2` profile changes the
  topic. ADR-009 proposes removing it.
