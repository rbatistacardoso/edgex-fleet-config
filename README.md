# edgex-fleet-config

An industrial gateway is the computer that reads measurements from equipment on the plant network and sends commands back to it. The software that does this comes from `edgex-platform` and uses EdgeX Foundry v4. This repository tells each gateway which equipment it serves, how to reach it and which readings to publish. It also contains the script that installs that configuration on the gateway.

For example, the packaging gateway reads from a CompactLogix controller called `Pkg-CompactLogix-01`. If the controller moves to a new IP address, change its `Host` in the gateway’s device list. That entry also asks the EtherNet/IP driver to read `PlcTelemetry` every five seconds. The controller’s *device profile* defines which readings that command returns and maps each one to a tag in the PLC program. For example, it maps the reading `MotorSpeed` to the tag `Motor_Speed`. [Packaging gateway device list](sites/plant-a/area-packaging/ipc-01/devices.yaml) · [Controller profile](sites/plant-a/area-packaging/ipc-01/profiles/pkg-compactlogix-01.yaml)

The gateway can then publish those readings over MQTT. Applications subscribe to a topic on an MQTT broker to receive them. For this controller, the topic is `plant-a/area-packaging/ipc-01/CompactLogix-PLC-Profile/Pkg-CompactLogix-01`. The first three parts come from the gateway’s identity in `site.env`. The last two identify the profile and the device that produced the readings. [Packaging gateway identity](sites/plant-a/area-packaging/ipc-01/site.env)

## Change the equipment attached to a gateway

Find the gateway under `sites/<plant>/<area>/<ipc>/`, where `<ipc>` identifies the industrial computer. Its `devices.yaml` has an entry for each device. When adding equipment, set `serviceName` to the driver that speaks its protocol, `profileName` to the name declared inside the profile, and `protocols` to the connection settings for that driver.

Put a profile in the shared [profiles directory](profiles/) when its register or command map belongs to an instrument model. For a programmable controller (PLC), the available signals usually depend on the program loaded onto that particular controller. Keep its profile in the gateway’s own `profiles/` directory. For EtherNet/IP, each resource needs an `attributes.tagName` that matches the tag in the PLC program. [Packaging controller profile](sites/plant-a/area-packaging/ipc-01/profiles/pkg-compactlogix-01.yaml)

Use the device’s `autoEvents` to choose what the gateway reads periodically and how often. Each `sourceName` must identify a read-only resource or a read-only device command. Keep writable resources (`W` or `RW`), such as setpoints, out of this schedule. To monitor a setpoint, use its read-only feedback signal. Applications can still request individual readings through the EdgeX `core-command` service. Set `ds-pushevent=true` on a request if the resulting reading should also go onto the EdgeX message bus for exporters to receive.

To add a gateway, create its directory with a device list and a `site.env` containing `SITE_PLANT`, `SITE_AREA` and `SITE_IPC`. Then add its path relative to `sites/` and its SSH hostname or IP address on one line in [gateways.txt](gateways.txt). The deployment script visits those hosts in file order.

## Review what a gateway will receive

From the repository root, run the following command to prepare the packaging gateway’s files on your machine. It requires Docker Compose and runs the same configuration checks as a deployment.

```bash
scripts/deploy.sh --render-only plant-a/area-packaging/ipc-01
```

Open `.rendered/plant-a/area-packaging/ipc-01/`. This directory holds the files the gateway will run from under `/opt/edgex`. Make edits in the source files because each render rebuilds the directory.

| File in the generated directory | Where its contents come from |
| --- | --- |
| `compose.yaml` | The shared [Compose file](compose.yaml) (imported from the platform release archive) selects the service images and pins upstream EdgeX tags plus `${STACK_VERSION}` for custom images. |
| `activate.sh` | The script used by both `make up` and the remote deployment to start services and register equipment. |
| `devices.yaml` | The selected gateway’s device list. |
| `profiles/` | The shared profiles plus the profiles specific to this gateway. These are the production definitions. The example profiles in `edgex-platform/dev/profiles/` can evolve independently. |
| `.env` | The script joins [fleet.env](fleet.env), which sets `REGISTRY`, `STACK_VERSION`, and optional services, with the gateway’s `site.env`. Compose reads the result and reports an error if any required value is missing. |
| `app-mqtt-export.yaml`, `app-timescale-export.yaml`, `rules.json` | The exporter settings and processing rules from the repository root. Each gateway receives the same files. |

Omit the site argument to generate directories for every host in `gateways.txt`. To run just the checks used in CI, run `python3 scripts/lint_fleet.py`. It checks the gateway inventory, site files, profiles and scheduled readings, requires `edgex-config-sync validate` to pass for each site, and catches service ports exposed beyond `127.0.0.1` and paths that depend on another checkout.

For equipment validation, set `CONFIG_SYNC_BIN` to the validator executable, install Go and point `PLATFORM` at the matching platform checkout, or have the pinned validator image available locally. With `--no-docker`, use one of the first two options.

## Run a site locally

With Docker Compose 2.24 or later and an `edgex-platform` checkout alongside this repository, you can run the packaging configuration on your own machine.

```bash
make run SITE=plant-a/area-packaging/ipc-01
make check
```

`make run` checks the files, builds the custom images, prepares the selected directory and starts the services locally. The drivers use the equipment addresses in that site’s device list. `make check` asks the EdgeX device registry (`core-metadata`) for its registered devices. Look for `Pkg-CompactLogix-01` alongside `device-ethernetip`. This check confirms registration even if your machine cannot reach the controller.

Without `SITE`, Make selects `dat/proton/control-cabinet`. Set `PLATFORM` if your platform checkout is somewhere other than `../edgex-platform`. The local build uses the source currently in that checkout and gives the images the tags in `compose.yaml`, so their contents can differ from the published images. All sites use the same container names. Stop one before starting another.

```bash
make down SITE=plant-a/area-packaging/ipc-01
```

This keeps the EdgeX database. Run `make help` for other targets, including how to inspect logs.

## Deploy to a gateway

You need SSH access to the target, `rsync` on both machines, and Docker Compose 2.24 or later and `iptables` on the gateway. To apply a change to the packaging gateway, run this from the repository root.

```bash
scripts/deploy.sh plant-a/area-packaging/ipc-01
```

1. The script checks the configuration and prepares the files locally. Over SSH, it looks for a `DROP` in the gateway’s `DOCKER-USER` or `FORWARD` firewall chain before creating `/opt/edgex`. This is a prerequisite for a gateway connected to both the plant and IT networks. Verifying isolation between the interfaces requires checking which traffic the firewall actually drops.
2. The script copies the files with `rsync`, sets `.env` to mode `600` and mirrors the profiles directory. Removing a profile here removes its file on the gateway. EdgeX can retain a previously registered profile in `core-metadata`.
3. Docker Compose starts the services with `--pull missing --remove-orphans`, recreates `app-mqtt-export` (and, when enabled, `app-timescale-export` and `rules-engine`) so bind-mounted config edits take effect, and then runs `edgex-config-sync` synchronously (`--profile sync run --rm --no-deps`) to load profiles and reconcile `devices.yaml`.
4. Look for `edgex-config-sync: OK` followed by `all services: OK`. The sync job allows 120 seconds for dependencies such as drivers and metadata to become ready. The script verifies that `edgex-core-common-config-bootstrapper` exited `0` and that every long-running service stays running (and healthy when it defines a healthcheck) with no restarts over 15 seconds. A failed check prints diagnostic logs and stops the rollout.

Run `scripts/deploy.sh` without arguments to deploy every listed gateway. Set `SSH_USER` to choose the remote account, `REMOTE_SUDO` to change the default `sudo` prefix (use an empty value for root), or `DEPLOY_DIR` to change the installation directory.

The drivers, MQTT exporter and TimescaleDB exporter start with `-o`, which tells them to overwrite their settings in the EdgeX configuration service (`core-keeper`) at startup. Make lasting changes in the configuration the services load at startup. Changes made through the runtime API last only until the next restart. [Deployment walkthrough in Portuguese](docs/DEPLOY.md)

When upgrading custom images, update `version` in `edgex-platform/stack/manifest.yaml`, commit, and run `make release` in `edgex-platform`, then run `make import-stack VERSION=X.Y.Z` in this repository. It reads `dist/edge-stack-X.Y.Z.tar.gz` from the platform checkout. Use `STACK_ARCHIVE=/path/to/archive` for an archive stored elsewhere. Review and commit `compose.yaml`, `fleet.env` and `stack.lock.json` together. The lock records the version and Compose checksum so lint can check the import offline. A gateway downloads an image only when its tag is missing locally, so reusing a published tag can leave gateways running different code. Deploy the new version to one gateway first, then roll it out to the rest.

## Configure where readings go

**MQTT.** Set the external broker in [app-mqtt-export.yaml](app-mqtt-export.yaml). Compose supplies a topic prefix and MQTT client ID from each gateway’s identity. If the broker requires authentication, set `AuthMode` and `SecretName: "mqtt"` and pass `WRITABLE_INSECURESECRETS_MQTT_SECRETDATA_USERNAME` and `WRITABLE_INSECURESECRETS_MQTT_SECRETDATA_PASSWORD` to the exporter through a gateway-local environment file. Add that file to the MQTT service’s `env_file` in the platform Compose file and import the resulting release. Only the TimescaleDB exporter currently loads `secrets.env`.

**TimescaleDB.** To save readings in a database, create the destination table first. The platform checkout has an example in `app-services/app-timescale-export/schema.sql`. Set `Host` and `Database` in the exporter configuration, then use `InsertSQL` and `Columns` to map reading fields to the table. The file also lists the available fields and filters. [TimescaleDB exporter configuration](app-timescale-export.yaml)

Create `/opt/edgex/secrets.env` by hand on each gateway with mode `600` and replace the placeholders below with the database credentials. Keep passwords outside Git. Deployment preserves this file. For a local run, `make render` copies a gitignored `secrets.env` from the repository root into the generated directory if present.

```dotenv
WRITABLE_INSECURESECRETS_TIMESCALE_SECRETDATA_USERNAME=...
WRITABLE_INSECURESECRETS_TIMESCALE_SECRETDATA_PASSWORD=...
```

**Processing rules.** To process events on the gateway, define streams and rules for eKuiper in [rules.json](rules.json). Each rule is a JSON string whose `id` matches its key. Set `"triggered": false` to create the rule in a stopped state. At startup the engine imports this file into an empty data directory. Save lasting changes here because rules added through the gateway’s eKuiper API at `127.0.0.1:59720` disappear on restart.

To start the database exporter or rules engine, set `COMPOSE_PROFILES` in `fleet.env` to `timescale`, `rules` or `rules,timescale` and deploy. For a local run with images already built, use `make up SITE=plant-a/area-packaging/ipc-01 PROFILES=rules,timescale`.

If a destination becomes unavailable, each exporter’s `Writable.StoreAndForward` settings control how it retries delivery. Set `RetryInterval` for the time between attempts and `MaxRetryCount` for the retry limit. A limit of `0` retries indefinitely. The Portuguese wiki follows a reading through the gateway and explains how to check delivery. [Data flow](docs/DADOS.md) · [Wiki index](docs/README.md)
