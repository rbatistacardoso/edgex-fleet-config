# edgex-fleet-config

Declarative production topology and per-gateway physical configuration for the EdgeX Foundry v4 dual-homed IoT gateway fleet, plus an SSH deploy script.

## Structure

- `compose.yaml` — Single production EdgeX v4 stack combining official EdgeX images with custom images (`device-ethernetip`, `device-ascii-stream`, `edgex-config-sync`) and untouched upstream `device-modbus`. All image tags are pinned here. Site identity is injected into `app-mqtt-export` as EdgeX environment overrides (MQTT topic and client ID).
- `app-mqtt-export.yaml` — Static export pipeline config (broker, Store-and-Forward), identical on every gateway.
- `fleet.env` — Fleet-wide variables (`REGISTRY`).
- `profiles/` — Device profile catalog: reusable profiles for purchased instruments with a fixed variable map (e.g. ASCII stream, Modbus meters). Deployed to every gateway.
- `sites/<plant>/<area>/<ipc>/` — Per-gateway physical identity: `devices.yaml` (devices reconciled by `edgex-config-sync`), `site.env` (`SITE_PLANT`, `SITE_AREA`, `SITE_IPC` only) and optional `profiles/` for profiles that belong to this gateway only (typically one per PLC program, 1:1 with a device).
- `gateways.txt` — Which gateways exist: `<site_rel_path> <host>`, deployed top to bottom.
- `scripts/deploy.sh` — Deploys over SSH, one gateway at a time (see below).
- `scripts/lint_fleet.py` — CI guardrail enforcing `127.0.0.1:` port binding, zero cross-repo path coupling, and valid site and gateway files.

## How a gateway is built

Each gateway runs from `/opt/edgex` containing:

| File on gateway | Source in repo |
|---|---|
| `compose.yaml` | `compose.yaml` |
| `app-mqtt-export.yaml` | `app-mqtt-export.yaml` |
| `devices.yaml` | `sites/<site>/devices.yaml` |
| `.env` | `fleet.env` + `sites/<site>/site.env`, concatenated |
| `profiles/` | `profiles/*` + `sites/<site>/profiles/*`, merged |

`edgex-config-sync` uploads `profiles/` and then reconciles `devices.yaml` into core-metadata. The profiles baked into the `edgex-config-sync` image are dev/test samples from `edgex-platform` and are not used in production. There is no templating: compose reads `.env` and fails to start if `REGISTRY` or any `SITE_*` value is missing.

## Validation

Run the CI guardrail linter before merging changes (needs Docker Compose):
```bash
python3 scripts/lint_fleet.py
```

Build the bundles locally without touching any gateway, to review them in `.rendered/<site>/`:
```bash
scripts/deploy.sh --render-only
```

## Deploy

Requires SSH access to the gateways and `rsync` on both ends. Gateways need Docker Compose v2, `iptables` and `curl`.

Deploy every gateway in `gateways.txt`:
```bash
scripts/deploy.sh
```

Deploy specific gateways only:
```bash
scripts/deploy.sh plant-a/area-packaging/ipc-01
```

For each gateway, in order, stopping the whole rollout at the first failure:

1. **Preflight:** refuse to deploy unless iptables has a DROP rule in `DOCKER-USER` or `FORWARD` (IT↔OT forwarding blocked), then create `/opt/edgex`.
2. **Copy** the bundle with `rsync` (`.env` is mode 600; `profiles/` is mirrored, so removed profiles leave the gateway).
3. **Start:** `docker compose up -d --pull missing --remove-orphans`, then re-run the one-shot `edgex-config-sync` so `devices.yaml` is reconciled into core-metadata.
4. **Health gates:** `edgex-config-sync` must exit 0, and core-metadata must answer `/api/v3/ping` on `127.0.0.1:59881`.

Options are set through environment variables: `SSH_USER`, `REMOTE_SUDO` (default `sudo`; set it empty when connecting as root), `DEPLOY_DIR` (default `/opt/edgex`).

## Common changes

- **Add a gateway:** create `sites/<plant>/<area>/<ipc>/` with `devices.yaml` and `site.env`, and add a line to `gateways.txt`.
- **Change a gateway's devices:** edit its `devices.yaml` and deploy that gateway.
- **Choose what is exported:** list in each device's `autoEvents` only what should be monitored continuously; those readings go to the external MQTT broker. Everything else stays on demand through core-command, which does not publish to the message bus unless the request sets `ds-pushevent=true`. **Rule: resources written to the device (`readWrite` `W` or `RW`, e.g. setpoints and commands) never go in `autoEvents`**; an `autoEvent` source is a read-only resource or a read-only deviceCommand. Monitor a setpoint through its readback instead.
- **Add a PLC:** put its profile in `sites/<site>/profiles/` (every EtherNet/IP resource needs `attributes.tagName`) and its device in `devices.yaml`.
- **Add a purchased instrument type:** put its profile in `profiles/` so every gateway can use it.
- **Upgrade images:** change the pinned tags in `compose.yaml`, deploy one gateway first, then the rest.
- **Enable MQTT authentication:** set `AuthMode` and `SecretName: "mqtt"` in `app-mqtt-export.yaml`, and supply the credentials on each gateway outside the repo (for example an `env_file:` with `WRITABLE_INSECURESECRETS_MQTT_SECRETDATA_USERNAME` / `..._PASSWORD`).
