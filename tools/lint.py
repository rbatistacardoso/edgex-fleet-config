#!/usr/bin/env python3
"""CI guardrail for edgex-fleet. Run on every merge request.

  python3 tools/lint.py                      # structure, references, compose security rules
  python3 tools/lint.py --base origin/main   # + stacks/<version>/ are write-once
  python3 tools/lint.py --validator          # + driver contracts via `edgex-config-sync validate`
                                             #   (config-sync image of the fleet's stack release)
  python3 tools/lint.py --no-docker          # skip checks that need the docker CLI
"""

from __future__ import annotations

import argparse
import ipaddress
import json
import os
import re
import subprocess
import sys

from fleetlib import (
    GATEWAY_ID_RE,
    GATEWAY_KEYS_OPTIONAL,
    GATEWAY_KEYS_REQUIRED,
    ROOT,
    FleetError,
    gateway_dirs,
    load_devices,
    load_fleet,
    load_gateway,
    load_manifest,
    read_yaml,
    stack_dir,
    used_services,
)

errors: list[str] = []
warnings: list[str] = []


def err(msg: str) -> None:
    errors.append(msg)


def warn(msg: str) -> None:
    warnings.append(msg)


# --------------------------------------------------------------------------- stacks

def lint_stack_compose_raw(version: str) -> None:
    path = stack_dir(version) / "compose.yaml"
    for lineno, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        s = line.strip()
        if s.startswith("#"):
            continue
        where = f"stacks/{version}/compose.yaml:{lineno}"
        if "../" in s or "..\\" in s:
            err(f"{where} contains a parent path '..'")
        if "docker.sock" in s:
            err(f"{where} mounts docker.sock (prohibited)")
        if re.search(r":latest\b", s):
            err(f"{where} uses unpinned ':latest'")


def lint_stack_compose_resolved(version: str, manifest: dict) -> None:
    """Resolve compose with every driver enabled and dummy gateway values."""
    env = {
        **os.environ,
        "REGISTRY": str(manifest.get("registry", "registry.invalid")),
        "STACK_VERSION": version,
        "GATEWAY_ID": "lint",
        "MQTT_TOPIC_ROOT": "lint/lint/lint",
        "COMPOSE_PROFILES": ",".join(manifest.get("device_services", [])),
        "MQTT_BROKER_ADDRESS": "ssl://lint.invalid:8883",
        "SAF_RETRY_INTERVAL": "30s",
        "SAF_MAX_RETRY_COUNT": "1",
    }
    proc = subprocess.run(
        ["docker", "compose", "-f", str(stack_dir(version) / "compose.yaml"), "config", "--format", "json"],
        cwd=str(stack_dir(version)), env=env, capture_output=True, text=True,
    )
    if proc.returncode != 0:
        err(f"stacks/{version}: docker compose config failed: {proc.stderr.strip()}")
        return
    services = json.loads(proc.stdout).get("services", {})

    for name, svc in services.items():
        where = f"stacks/{version} service '{name}'"
        if "build" in svc:
            err(f"{where} uses build: (stacks reference released images only)")
        if svc.get("privileged") is True:
            err(f"{where} sets privileged: true")
        if svc.get("network_mode") == "host":
            err(f"{where} uses network_mode: host (prohibited on a dual-homed host)")
        if svc.get("cap_add"):
            err(f"{where} sets cap_add")
        image = svc.get("image", "")
        if not image or image.endswith(":latest") or ":" not in image.rsplit("/", 1)[-1]:
            err(f"{where} image '{image}' must carry an explicit tag")
        ports = svc.get("ports", [])
        if name in ("postgres", "mqtt-broker") and ports:
            err(f"{where} must never publish host ports")
        for p in ports:
            host_ip = p.get("host_ip", "") if isinstance(p, dict) else str(p).split(":")[0]
            if host_ip != "127.0.0.1":
                err(f"{where} publishes a port on {host_ip or '0.0.0.0'!r} (must be 127.0.0.1)")

    for drv in manifest.get("device_services", []):
        svc = services.get(drv)
        if svc is None:
            err(f"stacks/{version}: manifest lists {drv} but compose has no such service")
            continue
        if svc.get("profiles") != [drv]:
            err(f"stacks/{version}: service {drv} must have profiles: [{drv}]")
        if svc.get("container_name") != f"edgex-{drv}":
            err(f"stacks/{version}: service {drv} must have container_name: edgex-{drv}")


def lint_stacks(current: str, use_docker: bool) -> dict[str, dict]:
    manifests: dict[str, dict] = {}
    base = ROOT / "stacks"
    versions = sorted(p.name for p in base.iterdir() if p.is_dir()) if base.is_dir() else []
    for version in versions:
        try:
            manifest = load_manifest(version)
        except FleetError as exc:
            err(str(exc))
            continue
        if str(manifest.get("version")) != version:
            err(f"stacks/{version}: manifest version {manifest.get('version')!r} != folder name")
        if not isinstance(manifest.get("device_services"), list) or not manifest["device_services"]:
            err(f"stacks/{version}: manifest must list device_services")
        manifests[version] = manifest
        lint_stack_compose_raw(version)
        if use_docker:
            lint_stack_compose_resolved(version, manifest)
        if version != current:
            warn(f"stacks/{version} is not the fleet's stack_version (keep it only while a rollback to it may be needed)")
    if current not in manifests:
        err(f"fleet.yml: stack_version {current} has no valid stacks/{current}/ (import it with tools/import_stack.py)")
    return manifests


def lint_stack_immutability(base_ref: str) -> None:
    """A stack folder that exists on base_ref must not change."""
    proc = subprocess.run(
        ["git", "diff", "--name-status", base_ref, "--", "stacks/"],
        cwd=str(ROOT), capture_output=True, text=True,
    )
    if proc.returncode != 0:
        err(f"git diff against {base_ref} failed: {proc.stderr.strip()}")
        return
    for line in proc.stdout.splitlines():
        status, path = line.split("\t", 1)[0], line.split("\t")[-1]
        version = path.split("/")[1] if path.count("/") >= 2 else ""
        exists_on_base = subprocess.run(
            ["git", "cat-file", "-e", f"{base_ref}:stacks/{version}/manifest.yaml"],
            cwd=str(ROOT), capture_output=True,
        ).returncode == 0
        if exists_on_base and status != "D":
            err(f"{path}: stacks are write-once; import a new version instead of editing {version}")


# --------------------------------------------------------------------------- profiles

def lint_profiles() -> dict[str, dict]:
    catalog: dict[str, dict] = {}
    for path in sorted((ROOT / "profiles").rglob("*")):
        if path.suffix.lower() not in (".yaml", ".yml"):
            continue
        rel = path.relative_to(ROOT)
        try:
            doc = read_yaml(path)
        except FleetError as exc:
            err(str(exc))
            continue
        name = doc.get("name") if isinstance(doc, dict) else None
        if not name:
            err(f"{rel}: profile has no name")
            continue
        if name in catalog:
            err(f"{rel}: profile name {name!r} already defined in {catalog[name]['_path']}")
            continue
        if not doc.get("deviceResources"):
            err(f"{rel}: profile {name!r} has no deviceResources")
        doc["_path"] = rel
        catalog[name] = doc
    if not catalog:
        err("profiles/: catalog is empty")
    return catalog


def profile_sources(profile: dict) -> set[str]:
    names = {r.get("name") for r in profile.get("deviceResources") or []}
    names |= {c.get("name") for c in profile.get("deviceCommands") or []}
    return names


# --------------------------------------------------------------------------- gateways

def lint_gateways(manifest: dict, catalog: dict[str, dict]) -> list[dict]:
    gateways = []
    seen_ips: dict[str, str] = {}
    seen_topics: dict[str, str] = {}
    seen_devices: dict[str, str] = {}
    referenced_profiles: set[str] = set()

    for path in gateway_dirs():
        gid = path.name
        if not GATEWAY_ID_RE.match(gid):
            err(f"gateways/{gid}: id must match {GATEWAY_ID_RE.pattern}")
        for f in path.iterdir():
            if f.name not in ("gateway.yml", "devices.yaml", "README.md"):
                err(f"gateways/{gid}/{f.name}: unexpected file (no per-gateway overrides; see ADR-004)")
        try:
            gw = load_gateway(path)
            devices = load_devices(path)
        except FleetError as exc:
            err(str(exc))
            continue

        keys = set(gw) - {"id", "dir"}
        for missing in sorted(GATEWAY_KEYS_REQUIRED - keys):
            err(f"gateways/{gid}/gateway.yml: missing {missing}")
        for unknown in sorted(keys - GATEWAY_KEYS_REQUIRED - GATEWAY_KEYS_OPTIONAL):
            err(f"gateways/{gid}/gateway.yml: unknown key {unknown}")

        ip = str(gw.get("mgmt_ip", ""))
        try:
            ipaddress.ip_address(ip)
        except ValueError:
            err(f"gateways/{gid}: mgmt_ip {ip!r} is not an IP address")
        if ip in seen_ips:
            err(f"gateways/{gid}: mgmt_ip {ip} already used by {seen_ips[ip]}")
        seen_ips[ip] = gid

        topic = str(gw.get("topic_root", "")).strip("/")
        if not topic or any(c in topic for c in "#+ "):
            err(f"gateways/{gid}: topic_root {topic!r} is empty or has MQTT wildcards/spaces")
        if topic in seen_topics:
            err(f"gateways/{gid}: topic_root {topic} collides with {seen_topics[topic]}")
        seen_topics[topic] = gid

        nets = []
        for cidr in gw.get("ot_networks") or []:
            try:
                nets.append(ipaddress.ip_network(cidr))
            except ValueError:
                err(f"gateways/{gid}: ot_networks entry {cidr!r} is not a CIDR")

        shipped = set(manifest.get("device_services", []))
        if not devices:
            err(f"gateways/{gid}/devices.yaml: deviceList is empty")
        for d in devices:
            name, svc, prof = d.get("name"), d.get("serviceName"), d.get("profileName")
            where = f"gateways/{gid} device {name!r}"
            if not (name and svc and prof):
                err(f"{where}: name, serviceName and profileName are required")
                continue
            if name in seen_devices:
                err(f"{where}: device name already used on {seen_devices[name]} (names are plant-wide ids)")
            seen_devices[name] = gid
            if manifest and svc not in shipped:
                err(f"{where}: {svc} is not shipped by stack {manifest.get('version')}; "
                    f"it needs a stack release that includes it")
            if prof not in catalog:
                err(f"{where}: profile {prof!r} not in profiles/")
            else:
                referenced_profiles.add(prof)
                sources = profile_sources(catalog[prof])
                for ae in d.get("autoEvents") or []:
                    if ae.get("sourceName") not in sources:
                        err(f"{where}: autoEvent sourceName {ae.get('sourceName')!r} not in profile {prof!r}")
            for proto, props in (d.get("protocols") or {}).items():
                for key in ("Address", "Host"):
                    value = str((props or {}).get(key, ""))
                    try:
                        addr = ipaddress.ip_address(value)
                    except ValueError:
                        continue
                    if nets and not any(addr in n for n in nets):
                        err(f"{where}: {proto}.{key} {addr} outside ot_networks {[str(n) for n in nets]}")

        gateways.append({**gw, "services": used_services(devices)})

    for name, prof in catalog.items():
        if name not in referenced_profiles:
            warn(f"{prof['_path']}: profile {name!r} is not used by any gateway")
    return gateways


def run_validator(gateways: list[dict], manifest: dict) -> None:
    """Driver-level contract checks, owned by edgex-platform, run with the fleet's stack image."""
    for gw in gateways:
        image = f"{manifest['registry']}/edgex-config-sync:{manifest['version']}"
        cmd = [
            "docker", "run", "--rm",
            "-v", f"{ROOT / 'profiles'}:/profiles:ro",
            "-v", f"{gw['dir']}/devices.yaml:/config/devices.yaml:ro",
            "-e", f"ALLOWED_SERVICES={','.join(manifest['device_services'])}",
            "-e", f"OT_NETWORKS={','.join(gw.get('ot_networks') or [])}",
            image, "validate",
        ]
        proc = subprocess.run(cmd, capture_output=True, text=True)
        if proc.returncode != 0:
            err(f"gateways/{gw['id']}: {image} validate failed:\n{(proc.stderr or proc.stdout).strip()}")


# --------------------------------------------------------------------------- main

def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", help="git ref to check stack immutability against (e.g. origin/main)")
    ap.add_argument("--validator", action="store_true", help="run edgex-config-sync validate per gateway")
    ap.add_argument("--no-docker", action="store_true", help="skip checks that need the docker CLI")
    args = ap.parse_args()

    try:
        fleet = load_fleet()
    except FleetError as exc:
        print(f"LINT ERROR: {exc}", file=sys.stderr)
        return 1
    current = fleet["stack_version"]

    manifests = lint_stacks(current, use_docker=not args.no_docker)
    if args.base:
        lint_stack_immutability(args.base)
    catalog = lint_profiles()
    manifest = manifests.get(current, {})
    gateways = lint_gateways(manifest, catalog)
    if args.validator and not errors:
        run_validator(gateways, manifest)

    for w in warnings:
        print(f"lint warning: {w}")
    for e in errors:
        print(f"LINT ERROR: {e}", file=sys.stderr)
    if errors:
        print(f"\n{len(errors)} error(s).", file=sys.stderr)
        return 1
    print(f"edgex-fleet lint PASSED: {len(gateways)} gateway(s), {len(catalog)} profile(s), "
          f"stack {current}.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
