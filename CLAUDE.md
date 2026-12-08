# edgex-fleet-config

See `README.md` for structure and deploy, `AGENTS.md` for documentation writing guidelines, and `TODO.md` for open work (update it when an item is done or a new one appears).

## Rules

- Resources written to the device (`readWrite` `W` or `RW`) never go in a device's `autoEvents`. An `autoEvent` source must be a read-only resource or a deviceCommand made only of read-only resources. This may change later; until then, apply it to every `devices.yaml`.
- Run `python3 scripts/lint_fleet.py` after changing sites, profiles or `compose.yaml`.
- `docs/` holds plain-language guides in Portuguese, with diagrams, for a non-specialist reader. Update `docs/DEPLOY.md` whenever deploy behaviour changes (`scripts/deploy.sh`, `compose.yaml` start flags, health gates, image versioning).
