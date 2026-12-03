#!/usr/bin/env python3
"""Zero-dependency CI guardrail linter for edgex-fleet-config."""

from __future__ import annotations

import json
import os
import pathlib
import re
import subprocess
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent


def fail(msg: str) -> None:
    print(f"LINT ERROR: {msg}", file=sys.stderr)
    sys.exit(1)


def lint_raw_compose() -> None:
    raw = (ROOT / "compose.yaml").read_text(encoding="utf-8")
    # Check raw compose text before `docker compose config` resolves relative paths.
    for lineno, line in enumerate(raw.splitlines(), start=1):
        stripped = line.strip()
        if stripped.startswith("#"):
            continue
        if "../" in stripped or "..\\" in stripped:
            fail(f"compose.yaml:{lineno} contains relative parent path '..'")
        if "docker.sock" in stripped:
            fail(f"compose.yaml:{lineno} mounts docker.sock (prohibited)")
        if re.search(r":latest\b", stripped):
            fail(f"compose.yaml:{lineno} uses unpinned ':latest' tag")


def lint_compose_via_docker() -> None:
    compose_path = ROOT / "compose.yaml"
    env_vars = {
        "REGISTRY": "registry.local/edgex",
        "EDGEX_VERSION": "4.0.2",
        "EDGEX_APP_VERSION": "4.0.2",
        "DEVICE_MODBUS_VERSION": "4.0.2",
        "DEVICE_ETHERNETIP_VERSION": "1.0.0",
        "DEVICE_ASCII_STREAM_VERSION": "1.0.0",
        "CONFIG_SYNC_VERSION": "1.0.0",
    }
    proc = subprocess.run(
        ["docker", "compose", "-f", str(compose_path), "config", "--format", "json"],
        cwd=str(ROOT),
        env={**os.environ, **env_vars},
        capture_output=True,
        text=True,
    )
    if proc.returncode != 0:
        fail(f"docker compose config failed: {proc.stderr.strip()}")

    data = json.loads(proc.stdout)
    services = data.get("services", {})
    if not services:
        fail("compose.yaml has no services")

    for name, svc in services.items():
        if "build" in svc:
            fail(f"service '{name}' uses 'build:' — fleet config must only reference pinned image tags")
        if svc.get("privileged") is True:
            fail(f"service '{name}' sets privileged: true (prohibited)")
        if svc.get("network_mode") == "host":
            fail(f"service '{name}' uses network_mode: host (prohibited on dual-homed host)")
        if svc.get("cap_add"):
            fail(f"service '{name}' sets cap_add (prohibited)")

        image = svc.get("image", "")
        if not image or image.endswith(":latest"):
            fail(f"service '{name}' image '{image}' must use an explicit pinned tag")

        ports = svc.get("ports", [])
        if name in ("postgres", "mqtt-broker") and ports:
            fail(f"service '{name}' must never publish host ports")

        for p in ports:
            if isinstance(p, dict):
                host_ip = p.get("host_ip", "")
                if host_ip != "127.0.0.1":
                    fail(
                        f"service '{name}' publishes port with host_ip={host_ip!r} "
                        "(must be '127.0.0.1')"
                    )
            else:
                p_str = str(p)
                if not p_str.startswith("127.0.0.1:"):
                    fail(f"service '{name}' publishes port '{p_str}' without '127.0.0.1:'")


def lint_sites_and_groups() -> None:
    sites_dir = ROOT / "sites"
    for forbidden in ("versions.env", "compose.override.yaml", "compose.override.yml"):
        matches = list(sites_dir.rglob(forbidden))
        if matches:
            fail(f"per-IPC snowflake file forbidden: {matches[0]}")

    for ring_file in sorted((ROOT / "group_vars").glob("*.yml")):
        text = ring_file.read_text(encoding="utf-8")
        if not text.strip():
            fail(f"{ring_file} is empty")
        if ring_file.name != "all.yml":
            for key in (
                "edgex_version:",
                "edgex_app_version:",
                "device_modbus_version:",
                "device_ethernetip_version:",
                "device_ascii_stream_version:",
                "config_sync_version:",
            ):
                if key not in text:
                    fail(f"{ring_file} missing required ring pin '{key}'")

    for devices_file in sorted(sites_dir.rglob("devices.yaml")):
        text = devices_file.read_text(encoding="utf-8")
        if "deviceList:" not in text:
            fail(f"{devices_file} missing 'deviceList:'")
        names = re.findall(r"^\s*-\s*name:\s*(.+)$", text, flags=re.MULTILINE)
        services = re.findall(r"^\s*serviceName:\s*(.+)$", text, flags=re.MULTILINE)
        profiles = re.findall(r"^\s*profileName:\s*(.+)$", text, flags=re.MULTILINE)
        if not names or len(names) != len(services) or len(names) != len(profiles):
            fail(f"{devices_file} has mismatched name/serviceName/profileName entries")

    for host_vars in sorted(sites_dir.rglob("host_vars.yml")):
        hv = host_vars.read_text(encoding="utf-8")
        for key in ("site_plant:", "site_area:", "site_ipc:", "site_dir:"):
            if key not in hv:
                fail(f"{host_vars} missing '{key}'")


def main() -> None:
    lint_raw_compose()
    lint_compose_via_docker()
    lint_sites_and_groups()
    print("edgex-fleet-config lint PASSED (ports, isolation, boundary, rings, and site files valid).")


if __name__ == "__main__":
    main()
