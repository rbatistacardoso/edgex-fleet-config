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

## Kept as is on purpose

- **Inverted interlock logic.** `HolderVacIntlk-Mon` and `HolderArcIntlk-Mon` are `true` = Interlocked, unlike the other interlocks. Replicated from the IOC unchanged; there may be a reason. Revisit only with the PLC owner.
