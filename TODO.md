# TODO

Open work for this repository. Remove an item when it is done; record the decision where it belongs (README, profile, code).

## Accelerator PLC (`sites/dat/proton/control-cabinet`)

Profile converted once from the EPICS ether_ip IOC; it is now maintained by hand.

- [ ] **Pulse commands (`bo` with `HIGH 0.5`).** The IOC writes 1 and returns the tag to 0 after 0.5 s; EdgeX writes 1 and the tag stays at 1, so a repeated command produces no new edge in the PLC. Affects the 19 `-Cmd` resources (they carry `attributes.pulseMs: "500"`, ignored today). Decide where the pulse belongs before implementing. Doing it in `device-ethernetip` means the device service writes to the PLC on its own (the second write is not a command anyone sent). Alternatives to weigh: PLC-side reset/edge logic, the caller sending both writes, or a dedicated EdgeX service. Until then, do not send `-Cmd` commands through EdgeX to the real PLC.
- [ ] **Tag data types.** Get the PLC tag spreadsheet and confirm every `ai`/`ao` tag is REAL (`Float32` in the profile). A DINT/INT tag fails to read; change its `valueType` in the profile.
- [ ] **Scan rates.** `RFTowerThermoIntlk-Mon`, `RFQPSVolt-Mon` and `RFQPSCurr-Mon` are `I/O Intr` without an `S` flag in the IOC; 1 s was assumed. Confirm the intended rate (same spreadsheet review).
- [ ] **State names for binary readings.** `bi` PVs are published as `true`/`false`; the EPICS `ONAM`/`ZNAM` labels live only as profile attributes. Analyse whether names belong in EdgeX at all (and which service would add them) or in a consumer layer.
- [ ] **PLC address.** Set `Host` of `Accelerator-PLC-01` in `devices.yaml` (now `PLC_IP_ADDRESS`).
- [ ] **Gateway host.** Add `dat/proton/control-cabinet <host>` to `gateways.txt` once the gateway's address is known; until then the site is not deployed.

## Proton vacuum controllers (`sites/dat/proton/control-cabinet`)

- [ ] Replace each MKS `Host` and `Port` placeholder in `devices.yaml` with its actual TCP endpoint (literal values, not environment variables).
- [ ] Confirm 937A Simple Protocol and 937B native command mode, address 253. Match the converter to the 937B serial settings (factory: RS232, 9600 baud, 8N1, no hardware handshaking); use transparent TCP without newline translation. If another 937B address is required, adapt both query and ACK prefixes in the production profile. Never use broadcast address 254.
- [ ] Publish a new `device-ascii-stream` image with `SEMICOLON_FF` support and pin its published tag in `compose.yaml` before enabling this gateway. Version `1.0.0` does not support the native 937B framing.
- [ ] Adopt the read-only 937B profile from `edgex-platform/dev/profiles/mks-937b.yaml` (101 values, `{address}` placeholder; each device sets `Address` in `ascii-tcp`). Needs a platform release whose `device-ascii-stream` supports `Address` (added 2026-12-08, commit `95a3ec7`).

## Stack release

- [ ] Import the next platform release (`make import-stack VERSION=X.Y.Z`). It must include `edgex-platform` commit `672a8db`: release `1.0.0` runs `core-common-config-bootstrapper` through the image entrypoint, which never exits, so every service gated on `service_completed_successfully` stays `Created`. Fixing `compose.yaml` here directly breaks the release lock.

## NEC ion source (`sites/dat/proton/control-cabinet`, device `NEC-IonSource-01`)

Profile built from `st.cmd` only. The `.db` files that came with it (`diagnostics`, `hvdeck`, `lebt`, `rf`, `safety`) are the EtherNet/IP PLC databases already converted into `accelerator-plc.yaml`; the ion source's own `inputs.db` and `outputs.db`, which `st.cmd` loads, were not included.

- [ ] **Register names, units, scaling.** Get `inputs.db` and `outputs.db` from the IOC and rename `ReadInt0..5`, `WriteInt0..2` and `Bool0` (and the commands that list them), adding `units`, `scale` and limits. If the records use `asynUInt32Digital` with masks (st.cmd sets `PVDATATYPE=asynUInt32`), single bits of a register may be separate signals; device-modbus supports that with `attributes.bitOffset`.
- [ ] **Coil write function.** `st.cmd` configures `WriteBOOL` with function 1 (read coils). It is probably 5 (write single coil). Confirm with the IOC owner before writing `Bool0` through EdgeX.
- [ ] **Address and port.** Set `Address` (now `ION_SOURCE_IP_ADDRESS`) and confirm `Port` (`502` assumed; the IOC used `$(TCP_PORT)`).
- [ ] **Poll rate.** The IOC polled every 100 ms; the autoEvent reads `ion-source-inputs` every 1 s. Confirm the rate actually needed.

## Data export, rules and local run (added 2026-12-07)

End-to-end test done on 2026-12-07 in an isolated Docker-in-Docker copy of the `dat/proton/control-cabinet` bundle, with `NEC-IonSource-01` pointed at `modbus-sim`, a throwaway TimescaleDB loaded with `schema.sql` and both optional profiles on. Results: config-sync OK, ion source read on demand and by autoEvent, rows in TimescaleDB with plant/area/ipc filled, the example rule fired when started, a 30 s database outage was held by store-and-forward (26 events) and delivered when it came back, and every service stayed steady through the 15 s health gate. Two bugs it found are fixed: quoted `minimum`/`maximum` in `accelerator-plc.yaml` made core-metadata reject the profile (lint now catches quoted numbers), and `app-timescale-export` built without a stamped SDK version could not start store-and-forward (the Dockerfile now stamps it from `go.mod`). To repeat the test, copy a rendered bundle, replace `devices.yaml` with simulator addresses and add a `compose.override.yaml` with `timescale/timescaledb:2.32.2-pg16` and the simulator; never commit those changes.

- [ ] **Publish custom images for production.** All custom images now share `STACK_VERSION` in `fleet.env` (matching `edgex-platform/stack/manifest.yaml`). When ready to publish a release to the registry (covering the updated `edgex-config-sync` validator, `app-timescale-export` and `device-ascii-stream` `SEMICOLON_FF`), set `version` in `edgex-platform/stack/manifest.yaml`, commit any pending changes in `edgex-platform`, run `make release` there, and import the resulting bundle here with `make import-stack VERSION=X.Y.Z`.
- [ ] **TimescaleDB layout.** Set `Host`, `Database`, `InsertSQL` and `Columns` in `app-timescale-export.yaml` once the database design is known; the shipped values are an example (`edgex-platform/app-services/app-timescale-export/schema.sql`). Decide whether every reading goes to the database or only some devices/resources (`DeviceNames`, `ResourceNames`).
- [ ] **Store-and-forward retention.** `app-mqtt-export` drops an event after 100 retries x 30 s (about 50 min of outage); `app-timescale-export` retries forever (`MaxRetryCount: 0`), so a long outage grows the gateway's PostgreSQL until the disk fills. EdgeX has no size cap. Decide the accepted outage per destination and set `MaxRetryCount`/`RetryInterval` to match, and whether to monitor disk usage.
- [ ] **Rules.** Write the real rules in `rules.json` (the example is stopped and log-only). Decide whether rules stay fleet-wide or some become per-site, and which actions they take (log, MQTT, core-command writes; writes to a device need the same care as the autoEvents rule).
- [ ] **Commands through the external MQTT broker (not started).** `core-command` can take read/write requests from an external broker instead of HTTP: it subscribes to `edgex/command/request/<device>/<command>/<get|set>` and answers on `edgex/command/response/...` (plus `edgex/commandquery/...` to list devices and commands). The gateway connects out as a client, so no port opens to IT. It is off today (`ExternalMQTT.Enabled: false`; `compose.yaml` only sets `EXTERNALMQTT_URL` to the internal broker). To turn it on, set `EXTERNALMQTT_ENABLED=true` and `EXTERNALMQTT_URL` to the corporate broker. Decide first: broker authentication, TLS and ACLs (whoever can publish on the request topics can write to the PLC), per-gateway topics (all gateways share the broker, so the topics must carry the site identity), and whether `set` is allowed at all before the pulse-command item above is solved.
- [ ] **Credentials file.** `secrets.env` uses compose `env_file` with `required: false`, which needs Docker Compose 2.24 or later on every gateway. Confirm the gateways' version.

## Kept as is on purpose

- **Inverted interlock logic.** `HolderVacIntlk-Mon` and `HolderArcIntlk-Mon` are `true` = Interlocked, unlike the other interlocks. Replicated from the IOC unchanged; there may be a reason. Revisit only with the PLC owner.
