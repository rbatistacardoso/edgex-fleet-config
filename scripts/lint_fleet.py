#!/usr/bin/env python3
"""Check fleet packaging and run the offline equipment validator for each site."""

from __future__ import annotations

import json
import os
import pathlib
import re
import shutil
import subprocess
import sys
import tempfile

from stack_release import read_release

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
FLEET_KEYS = {"REGISTRY", "STACK_VERSION", "COMPOSE_PROFILES"}
# Device services shipped in compose.yaml (passed as ALLOWED_SERVICES to edgex-config-sync validate).
ALLOWED_SERVICES = ("device-modbus", "device-ethernetip", "device-ascii-stream")
# Compose profiles of the optional services in compose.yaml, switched on by COMPOSE_PROFILES in fleet.env.
OPTIONAL_PROFILES = ("timescale", "rules")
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
    env = {k: v for k, v in os.environ.items() if k not in ("REGISTRY", "STACK_VERSION") and k not in SITE_KEYS}
    try:
        proc = subprocess.run(
            [
                "docker", "compose", "-f", str(compose_path),
                "--env-file", str(ROOT / "fleet.env"), "--env-file", str(site_env),
                # Every profile, so optional services (timescale, rules, sync) are checked even while disabled.
                "--profile", "*",
                "config", "--format", "json",
            ],
            cwd=str(ROOT),
            env=env,
            capture_output=True,
            text=True,
        )
    except FileNotFoundError:
        fail("docker CLI not found in PATH (pass --no-docker to skip compose validation)")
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
        ref = image.rsplit("/", 1)[-1]
        if not image or (":" not in ref and "@" not in ref) or ref.endswith(":latest"):
            fail(f"service '{name}' image '{image}' must use an explicit pinned tag or digest")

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


def lint_fleet_env() -> dict[str, str]:
    fleet = read_env_file(ROOT / "fleet.env")
    if not fleet.get("REGISTRY"):
        fail("fleet.env must define REGISTRY")
    if not fleet.get("STACK_VERSION"):
        fail("fleet.env must define STACK_VERSION")
    for key in SITE_KEYS:
        if key in fleet:
            fail(f"fleet.env must not define per-site key '{key}'")
    unknown = sorted(set(fleet) - FLEET_KEYS)
    if unknown:
        fail(f"fleet.env defines unknown key(s): {', '.join(unknown)} (allowed: {', '.join(sorted(FLEET_KEYS))})")
    for profile in filter(None, (p.strip() for p in fleet.get("COMPOSE_PROFILES", "").split(","))):
        if profile not in OPTIONAL_PROFILES:
            fail(f"fleet.env COMPOSE_PROFILES lists unknown profile '{profile}' (known: {', '.join(OPTIONAL_PROFILES)})")
    return fleet


def lint_sites() -> list[pathlib.Path]:
    sites_dir = ROOT / "sites"
    for forbidden in ("versions.env", ".env", "compose.override.yaml", "compose.override.yml"):
        matches = list(sites_dir.rglob(forbidden))
        if matches:
            fail(f"per-IPC snowflake file forbidden: {matches[0]}")

    site_dirs = sorted({p.parent for filename in ("devices.yaml", "site.env") for p in sites_dir.rglob(filename)})
    for site_dir in site_dirs:
        rel = site_dir.relative_to(ROOT)
        if not (site_dir / "devices.yaml").is_file():
            fail(f"{rel} has site.env but no devices.yaml")
        if not (site_dir / "site.env").is_file():
            fail(f"{rel} has devices.yaml but no site.env")

        site_env = site_dir / "site.env"
        values = read_env_file(site_env)
        if sorted(values) != sorted(SITE_KEYS):
            fail(f"{site_env} must define exactly {', '.join(SITE_KEYS)} (found: {', '.join(values) or 'nothing'})")
        for key, value in values.items():
            if not SITE_VALUE_RE.match(value):
                fail(f"{site_env} {key}={value!r} must be letters, digits, '.', '_' or '-'")
    return site_dirs


def _profile_files(directory: pathlib.Path) -> list[pathlib.Path]:
    return sorted(p for p in directory.glob("*") if not p.name.startswith(".") and p.suffix in (".yaml", ".yml") and p.is_file())


def lint_gateways() -> None:
    seen_sites: set[str] = set()
    seen_hosts: set[str] = set()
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
        if pathlib.Path(site).is_absolute() or ".." in pathlib.Path(site).parts or not (site_dir / "site.env").is_file():
            fail(f"gateways.txt:{lineno} site '{site}' has no sites/{site}/site.env")
    if not seen_sites:
        fail("gateways.txt lists no gateways")


def lint_rules() -> None:
    """rules.json is eKuiper's boot-time ruleset: streams/tables are SQL, each rule a JSON string."""
    try:
        ruleset = json.loads((ROOT / "rules.json").read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        fail(f"rules.json is not valid JSON: {exc}")
    if not isinstance(ruleset, dict):
        fail("rules.json top-level value must be a JSON object")
    for section in ("streams", "tables", "rules"):
        if not isinstance(ruleset.get(section, {}), dict):
            fail(f"rules.json '{section}' must be an object")
    for rule_id, rule in ruleset.get("rules", {}).items():
        try:
            parsed = json.loads(rule)
        except (TypeError, json.JSONDecodeError) as exc:
            fail(f"rules.json rule '{rule_id}' must be a JSON string holding the rule: {exc}")
        if not isinstance(parsed, dict):
            fail(f"rules.json rule '{rule_id}' must decode to a JSON object")
        if parsed.get("id") != rule_id:
            fail(f"rules.json rule '{rule_id}' has id {parsed.get('id')!r}; the key and the id must match")


def _run_config_sync_validate(
    site_dir: pathlib.Path,
    fleet: dict[str, str],
    skip_docker: bool,
) -> None:
    """Validate the same catalog and site profiles that are bundled for this gateway."""
    rel = site_dir.relative_to(ROOT)
    allowed = ",".join(ALLOWED_SERVICES)
    with tempfile.TemporaryDirectory(prefix="edgex-lint-") as tmp:
        profiles_dir = pathlib.Path(tmp) / "profiles"
        profiles_dir.mkdir()
        for src in _profile_files(ROOT / "profiles") + _profile_files(site_dir / "profiles"):
            dest = profiles_dir / src.name
            if dest.exists():
                fail(f"{src.relative_to(ROOT)} has the same file name as a catalog profile in profiles/")
            shutil.copyfile(src, dest)
            dest.chmod(0o644)
        devices_file = site_dir / "devices.yaml"

        config_sync_bin = os.environ.get("CONFIG_SYNC_BIN", "").strip()
        platform_dir = pathlib.Path(os.environ.get("PLATFORM", str(ROOT.parent / "edgex-platform"))).resolve()
        config_sync_src = platform_dir / "config-sync"

        cwd = None
        env = {
            **os.environ,
            "PROFILES_DIR": str(profiles_dir),
            "DEVICES_FILE": str(devices_file),
            "ALLOWED_SERVICES": allowed,
            "ALLOW_EMPTY_DEVICE_LIST": "false",
        }
        if config_sync_bin:
            command = [config_sync_bin, "validate"]
            runner = config_sync_bin
        elif shutil.which("go") and (config_sync_src / "go.mod").is_file():
            command = ["go", "run", ".", "validate"]
            cwd = config_sync_src
            runner = f"go run {config_sync_src.name}"
        elif not skip_docker and shutil.which("docker"):
            image = f"{fleet['REGISTRY']}/edgex-config-sync:{fleet['STACK_VERSION']}"
            # The image runs as uid 10001. Stage readable inputs inside our private temp dir.
            profiles_dir.chmod(0o755)
            mounted_devices = pathlib.Path(tmp) / "devices.yaml"
            shutil.copyfile(devices_file, mounted_devices)
            mounted_devices.chmod(0o644)
            command = [
                "docker", "run", "--rm", "--pull=never",
                "-e", "PROFILES_DIR=/profiles",
                "-e", "DEVICES_FILE=/config/devices.yaml",
                "-e", f"ALLOWED_SERVICES={allowed}",
                "-v", f"{profiles_dir}:/profiles:ro",
                "-v", f"{mounted_devices}:/config/devices.yaml:ro",
                image, "validate",
            ]
            runner = image
            env = None  # Container paths are passed with docker run -e.
        else:
            fail(f"{rel}: set CONFIG_SYNC_BIN, provide Go and the platform checkout, or install the stack's validator image locally")

        try:
            proc = subprocess.run(command, cwd=cwd, env=env, capture_output=True, text=True)
        except OSError as exc:
            fail(f"cannot start edgex-config-sync validate ({runner}) for {rel}: {exc}")
        if proc.returncode != 0:
            detail = (proc.stderr or proc.stdout).strip()
            fail(f"edgex-config-sync validate ({runner}) failed for {rel}:\n{detail}")
        print(f"{rel}: edgex-config-sync validate OK (via {runner})")


def main() -> None:
    skip_docker = False
    for arg in sys.argv[1:]:
        if arg == "--no-docker":
            skip_docker = True
        else:
            fail(f"unknown argument '{arg}' (supported: --no-docker)")

    lint_raw_compose()
    lint_rules()
    fleet = lint_fleet_env()
    try:
        read_release(ROOT)
    except (ValueError, OSError) as exc:
        fail(str(exc))
    sites = lint_sites()
    lint_gateways()

    for site in sites:
        _run_config_sync_validate(site, fleet, skip_docker)
        if not skip_docker:
            lint_compose_via_docker(site / "site.env")

    if skip_docker:
        print("NOTE: skipped docker compose validation (--no-docker)")
    print("edgex-fleet-config lint PASSED (ports, isolation, boundary, site, profile, autoEvents, rules and gateway files valid).")


if __name__ == "__main__":
    main()
