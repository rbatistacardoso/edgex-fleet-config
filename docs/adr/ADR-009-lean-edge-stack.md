# ADR-009: Leaner edge stack and explicit buffering policy

- **Status:** Proposed. Needs lab validation and answers on write requirements and outage tolerance.
- **Date:** 2026-12-05

## Proposal

The gateway's job is to acquire data and publish it to the plant broker.

- **Single egress:** publish only to MQTT. A central consumer writes to TimescaleDB. The
  documented per-gateway TimescaleDB exporter was never implemented; its variables were removed.
- **Drop `core-data`** (or set `PersistData: false`): it stores every reading in the local
  Postgres with no retention. In EdgeX 3+/4 drivers publish on the bus and the export service
  consumes from there. Validate on the lab bench.
- **Drop `core-command` and forbid `RW` resources by lint** unless `gateway.yml` allows writes,
  if the plant is acquisition-only.
- **Store-and-forward from a decision, not a default:** today 30 s × 100 retries ≈ 50 min of
  uplink outage before data is dropped. Agree on a window (e.g. 72 h) and derive
  `SAF_RETRY_INTERVAL`/`SAF_MAX_RETRY_COUNT`, a disk budget (readings/s × size × window), and a disk alarm.
- **Topic identifies the asset:** `<topic_root>/<device>` without `{profilename}`, so a profile
  `-v2` does not change topics. This is a consumer-facing change: announce it and roll it with a
  stack release.
- **Host baseline playbook:** chrony to the plant NTP (timestamps are made on the gateway), Docker
  `log-opts` limits, journald limits, firewall rules applied (not just checked), SSH on IT NIC only.
