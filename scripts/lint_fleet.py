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


SITE_KEYS = ("SITE_PLANT", "SITE_AREA", "SITE_IPC")
# Values become MQTT topic levels and a client ID: no separators, wildcards or spaces.
SITE_VALUE_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")


def read_env_file(path: pathlib.Path) -> dict[str, str]:
    values: dict[str, str] = {}
    for lineno, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        if "=" not in stripped:
            fail(f"{path}:{lineno} is not KEY=VALUE")
        key, value = stripped.split("=", 1)
        if key in values:
            fail(f"{path}:{lineno} redefines '{key}'")
        values[key] = value
    return values


def lint_compose_via_docker(site_env: pathlib.Path) -> None:
    compose_path = ROOT / "compose.yaml"
    # Same .env the gateway gets: fleet.env + site.env. Clear any shell values so they can't mask gaps.
    env = {k: v for k, v in os.environ.items() if k != "REGISTRY" and k not in SITE_KEYS}
    proc = subprocess.run(
        [
            "docker", "compose", "-f", str(compose_path),
            "--env-file", str(ROOT / "fleet.env"), "--env-file", str(site_env),
            "config", "--format", "json",
        ],
        cwd=str(ROOT),
        env=env,
        capture_output=True,
        text=True,
    )
    if proc.returncode != 0:
        fail(f"docker compose config failed for {site_env.relative_to(ROOT)}: {proc.stderr.strip()}")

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


def lint_fleet_env() -> None:
    fleet = read_env_file(ROOT / "fleet.env")
    if not fleet.get("REGISTRY"):
        fail("fleet.env must define REGISTRY")
    for key in SITE_KEYS:
        if key in fleet:
            fail(f"fleet.env must not define per-site key '{key}'")


def lint_sites() -> None:
    sites_dir = ROOT / "sites"
    for forbidden in ("versions.env", ".env", "compose.override.yaml", "compose.override.yml"):
        matches = list(sites_dir.rglob(forbidden))
        if matches:
            fail(f"per-IPC snowflake file forbidden: {matches[0]}")

    site_dirs = {p.parent for p in sites_dir.rglob("devices.yaml")} | {
        p.parent for p in sites_dir.rglob("site.env")
    }
    for site_dir in sorted(site_dirs):
        rel = site_dir.relative_to(ROOT)
        if not (site_dir / "devices.yaml").is_file():
            fail(f"{rel} has site.env but no devices.yaml")
        if not (site_dir / "site.env").is_file():
            fail(f"{rel} has devices.yaml but no site.env")

    for devices_file in sorted(sites_dir.rglob("devices.yaml")):
        text = devices_file.read_text(encoding="utf-8")
        if "deviceList:" not in text:
            fail(f"{devices_file} missing 'deviceList:'")
        names = re.findall(r"^\s*-\s*name:\s*(.+)$", text, flags=re.MULTILINE)
        services = re.findall(r"^\s*serviceName:\s*(.+)$", text, flags=re.MULTILINE)
        profiles = re.findall(r"^\s*profileName:\s*(.+)$", text, flags=re.MULTILINE)
        if not names or len(names) != len(services) or len(names) != len(profiles):
            fail(f"{devices_file} has mismatched name/serviceName/profileName entries")

    for site_env in sorted(sites_dir.rglob("site.env")):
        values = read_env_file(site_env)
        if sorted(values) != sorted(SITE_KEYS):
            fail(f"{site_env} must define exactly {', '.join(SITE_KEYS)} (found: {', '.join(values) or 'nothing'})")
        for key, value in values.items():
            if not SITE_VALUE_RE.match(value):
                fail(f"{site_env} {key}={value!r} must be letters, digits, '.', '_' or '-'")


def _strip_value(raw: str) -> str:
    """'"Foo"   # comment' -> 'Foo' (enough for the flat scalars these files use)."""
    value = raw.split(" #", 1)[0].strip()
    return value.strip("\"'")


def _profile_files(directory: pathlib.Path) -> list[pathlib.Path]:
    return sorted(p for p in directory.glob("*") if p.suffix in (".yaml", ".yml") and p.is_file())


def _read_profile(path: pathlib.Path) -> tuple[str, str]:
    """Return (profile name, deviceResources section text)."""
    text = path.read_text(encoding="utf-8")
    match = re.search(r"^name:\s*(.+)$", text, flags=re.MULTILINE)
    if not match or not _strip_value(match.group(1)):
        fail(f"{path.relative_to(ROOT)} has no top-level 'name:'")
    resources = re.search(r"^deviceResources:\s*\n(.*?)(?=^\S|\Z)", text, flags=re.MULTILINE | re.DOTALL)
    if not resources:
        fail(f"{path.relative_to(ROOT)} has no 'deviceResources:' section")
    return _strip_value(match.group(1)), resources.group(1)


def lint_profiles() -> None:
    """Catalog (profiles/) + per-site (sites/<site>/profiles/) must resolve every device's profileName."""
    catalog: dict[str, pathlib.Path] = {}
    catalog_files = _profile_files(ROOT / "profiles")
    for path in catalog_files:
        name, _ = _read_profile(path)
        if name in catalog:
            fail(f"profile name '{name}' defined twice: {catalog[name].relative_to(ROOT)} and {path.relative_to(ROOT)}")
        catalog[name] = path
    catalog_filenames = {p.name for p in catalog_files}

    for devices_file in sorted((ROOT / "sites").rglob("devices.yaml")):
        site_dir = devices_file.parent
        available = dict(catalog)
        for path in _profile_files(site_dir / "profiles"):
            rel = path.relative_to(ROOT)
            if path.name in catalog_filenames:
                fail(f"{rel} has the same file name as a catalog profile in profiles/")
            name, _ = _read_profile(path)
            if name in available:
                fail(f"{rel} redefines profile '{name}' (already in {available[name].relative_to(ROOT)})")
            available[name] = path

        text = devices_file.read_text(encoding="utf-8")
        services = [_strip_value(s) for s in re.findall(r"^\s*serviceName:\s*(.+)$", text, flags=re.MULTILINE)]
        profiles = [_strip_value(p) for p in re.findall(r"^\s*profileName:\s*(.+)$", text, flags=re.MULTILINE)]
        for service, profile in zip(services, profiles):
            if profile not in available:
                fail(
                    f"{devices_file.relative_to(ROOT)} uses profile '{profile}', which is neither in "
                    f"profiles/ nor in {site_dir.relative_to(ROOT)}/profiles/"
                )
            if service == "device-ethernetip":
                # The EtherNet/IP driver reads the CIP tag only from attributes.tagName.
                _, resources = _read_profile(available[profile])
                n_resources = len(re.findall(r"^\s*-\s*name:", resources, flags=re.MULTILINE))
                n_tags = len(re.findall(r"^\s*tagName:\s*\S", resources, flags=re.MULTILINE))
                if n_resources != n_tags:
                    fail(
                        f"{available[profile].relative_to(ROOT)}: every deviceResource of an EtherNet/IP "
                        f"profile needs attributes.tagName ({n_tags} of {n_resources} have one)"
                    )


def lint_gateways() -> list[pathlib.Path]:
    """Validate gateways.txt and return the site.env of every listed gateway."""
    seen_sites: set[str] = set()
    seen_hosts: set[str] = set()
    site_envs = []
    for lineno, line in enumerate((ROOT / "gateways.txt").read_text(encoding="utf-8").splitlines(), start=1):
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        parts = stripped.split()
        if len(parts) != 2:
            fail(f"gateways.txt:{lineno} must be '<site_rel_path> <host>'")
        site, host = parts
        if site in seen_sites or host in seen_hosts:
            fail(f"gateways.txt:{lineno} duplicates a site or host")
        seen_sites.add(site)
        seen_hosts.add(host)
        site_dir = ROOT / "sites" / site
        if ".." in pathlib.PurePosixPath(site).parts or not (site_dir / "site.env").is_file():
            fail(f"gateways.txt:{lineno} site '{site}' has no sites/{site}/site.env")
        site_envs.append(site_dir / "site.env")
    if not site_envs:
        fail("gateways.txt lists no gateways")
    return site_envs


def main() -> None:
    lint_raw_compose()
    lint_fleet_env()
    lint_sites()
    lint_profiles()
    for site_env in lint_gateways():
        lint_compose_via_docker(site_env)
    print("edgex-fleet-config lint PASSED (ports, isolation, boundary, site, profile and gateway files valid).")


if __name__ == "__main__":
    main()
