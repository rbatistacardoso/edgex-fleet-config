"""Shared loader for the fleet repository layout (used by lint, inventory and import).

Layout:
  fleet.yml                       fleet-wide settings, incl. the stack_version every gateway runs
  stacks/<version>/               imported stack release (manifest.yaml, compose.yaml, config/)
  profiles/**.yaml                device profile catalog
  gateways/<id>/gateway.yml       identity of one gateway
  gateways/<id>/devices.yaml      devices of that gateway
"""

from __future__ import annotations

import pathlib
import re

import yaml  # PyYAML ships with Ansible

ROOT = pathlib.Path(__file__).resolve().parent.parent
GATEWAY_ID_RE = re.compile(r"^[a-z0-9][a-z0-9-]{1,62}$")
GATEWAY_KEYS_REQUIRED = {"mgmt_ip", "topic_root"}
FLEET_KEYS_REQUIRED = {"stack_version", "edgex_deploy_dir", "mqtt_broker_address",
                       "saf_retry_interval", "saf_max_retry_count"}
GATEWAY_KEYS_OPTIONAL = {"description", "ot_networks"}


class FleetError(Exception):
    pass


def read_yaml(path: pathlib.Path):
    try:
        with path.open(encoding="utf-8") as fh:
            return yaml.safe_load(fh)
    except FileNotFoundError:
        raise FleetError(f"{path.relative_to(ROOT)} not found") from None
    except yaml.YAMLError as exc:
        raise FleetError(f"{path.relative_to(ROOT)}: invalid YAML: {exc}") from None


def load_fleet() -> dict:
    fleet = read_yaml(ROOT / "fleet.yml")
    if not isinstance(fleet, dict):
        raise FleetError("fleet.yml is empty or not a mapping")
    missing = FLEET_KEYS_REQUIRED - set(fleet)
    if missing:
        raise FleetError(f"fleet.yml: missing {', '.join(sorted(missing))}")
    fleet["stack_version"] = str(fleet["stack_version"])
    return fleet


def stack_dir(version: str) -> pathlib.Path:
    return ROOT / "stacks" / version


def load_manifest(version: str) -> dict:
    manifest = read_yaml(stack_dir(version) / "manifest.yaml")
    if not isinstance(manifest, dict):
        raise FleetError(f"stacks/{version}/manifest.yaml is empty or not a mapping")
    return manifest


def gateway_dirs() -> list[pathlib.Path]:
    base = ROOT / "gateways"
    return sorted(p for p in base.iterdir() if p.is_dir()) if base.is_dir() else []


def load_gateway(path: pathlib.Path) -> dict:
    gw = read_yaml(path / "gateway.yml")
    if not isinstance(gw, dict):
        raise FleetError(f"{path.relative_to(ROOT)}/gateway.yml is empty or not a mapping")
    gw = dict(gw)
    gw["id"] = path.name
    gw["dir"] = str(path)
    return gw


def load_devices(path: pathlib.Path) -> list[dict]:
    doc = read_yaml(path / "devices.yaml") or {}
    devices = doc.get("deviceList") if isinstance(doc, dict) else None
    if not isinstance(devices, list):
        raise FleetError(f"{path.relative_to(ROOT)}/devices.yaml must contain a deviceList")
    return devices


def used_services(devices: list[dict]) -> list[str]:
    return sorted({d.get("serviceName") for d in devices if d.get("serviceName")})
