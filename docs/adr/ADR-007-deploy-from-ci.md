# ADR-007: Deploy from the CI pipeline, one environment per gateway

- **Status:** Proposed. Depends on: can a central runner reach the IPCs' IT NIC over SSH?
- **Date:** 2026-12-05

## Proposal

- The deploy runs in a GitLab pipeline, not from a laptop: audit log, secrets in CI variables,
  no dependency on one person's machine.
- One GitLab Environment per gateway (`edge/<id>`): shows which commit/stack runs where, keeps
  history, and "re-deploy previous" is the rollback button.
- `resource_group: <id>` so two deploys never run on the same gateway.
- On merge, the pipeline computes affected gateways from the diff (its folder, a profile it uses;
  a change of `fleet.yml` affects all) and offers **manual** deploy jobs only for those.
- Every MR runs `tools/lint.py --base origin/main --validator`.
- Health gate extended end to end: the job subscribes to the broker and requires each declared
  device to publish within 3× its interval.
