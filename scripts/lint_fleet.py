#!/usr/bin/env python3
"""Zero-dependency CI guardrail linter for edgex-fleet-config."""

from __future__ import annotations

import json
import os
import pathlib
import re
import shutil
import subprocess
import sys
import tempfile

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
FLEET_KEYS = {"REGISTRY_HOST", "PLATFORM_REPO", "STACK_VERSION", "COMPOSE_PROFILES"}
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


def image_registry() -> str:
    """Registry path of the custom images, worked out by scripts/registry.sh as deploy.sh does."""
    proc = subprocess.run([str(ROOT / "scripts" / "registry.sh")], capture_output=True, text=True)
    if proc.returncode != 0 or not proc.stdout.strip():
        fail(f"scripts/registry.sh could not work out the image registry: {proc.stderr.strip()}")
    return proc.stdout.strip()


def lint_compose_via_docker(site_env: pathlib.Path) -> None:
    if shutil.which("docker") is None:
        fail("docker CLI not found in PATH (required to validate compose.yaml; pass --no-docker to skip compose validation)")
    compose_path = ROOT / "compose.yaml"
    # Same .env the gateway gets: fleet.env + site.env. Clear any shell values so they can't mask gaps.
    env = {k: v for k, v in os.environ.items() if k not in ("REGISTRY", "STACK_VERSION") and k not in SITE_KEYS}
    env["REGISTRY"] = image_registry()  # deploy.sh appends the same value to the gateway .env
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
    if "REGISTRY" in fleet:
        fail("fleet.env must not hard-code REGISTRY: set REGISTRY_HOST and PLATFORM_REPO, scripts/registry.sh adds the namespace")
    for key in ("REGISTRY_HOST", "PLATFORM_REPO"):
        if not fleet.get(key):
            fail(f"fleet.env must define {key}")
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


def _strip_comments(text: str) -> str:
    """Strip full-line and inline '#' comments outside single/double quotes."""
    out_lines = []
    for line in text.splitlines():
        in_single = False
        in_double = False
        cut = len(line)
        for i, ch in enumerate(line):
            if ch == "'" and not in_double:
                in_single = not in_single
            elif ch == '"' and not in_single:
                in_double = not in_double
            elif ch == "#" and not in_single and not in_double and (i == 0 or line[i - 1].isspace()):
                cut = i
                break
        out_lines.append(line[:cut])
    return "\n".join(out_lines)


def _strip_value(raw: str) -> str:
    """'"Foo"   # comment' -> 'Foo' (enough for the flat scalars these files use)."""
    value = _strip_comments(raw).strip()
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


def _section(text: str, key: str) -> str:
    """Body of a top-level YAML key (up to the next top-level key), or '' if absent."""
    match = re.search(rf"^{key}:\s*\n(.*?)(?=^\S|\Z)", text, flags=re.MULTILINE | re.DOTALL)
    return match.group(1) if match else ""


def _list_items(section: str) -> list[tuple[str, str]]:
    """Split a YAML list of mappings into (name, item text), one per `- name:` entry at list level."""
    first = re.search(r"^(\s*)-\s*name:", section, flags=re.MULTILINE)
    if not first:
        return []
    indent = re.escape(first.group(1))
    starts = [m.start() for m in re.finditer(rf"^{indent}-\s*name:", section, flags=re.MULTILINE)]
    items = []
    for start, end in zip(starts, starts[1:] + [len(section)]):
        item = section[start:end]
        name = re.match(r"\s*-\s*name:\s*(.+)$", item, flags=re.MULTILINE)
        if not name or not _strip_value(name.group(1)):
            fail(f"found list entry with empty '- name:' value:\n{item.splitlines()[0]}")
        items.append((_strip_value(name.group(1)), item))
    return items


def _read_write(item: str) -> str | None:
    values = re.findall(r"^\s*readWrite:\s*(.+)$", item, flags=re.MULTILINE)
    return _strip_value(values[0]) if len(values) == 1 else None


def _read_only_sources(path: pathlib.Path) -> tuple[set[str], dict[str, str]]:
    """Return (read-only source names, {other source name: why it is not read-only}) of a profile."""
    rel = path.relative_to(ROOT)
    text = path.read_text(encoding="utf-8")
    resources: dict[str, str] = {}
    for name, item in _list_items(_section(text, "deviceResources")):
        rw = _read_write(item)
        if rw is None:
            fail(f"{rel}: deviceResource '{name}' must have exactly one properties.readWrite")
        resources[name] = rw

    read_only = {name for name, rw in resources.items() if rw == "R"}
    not_read_only = {name: f"resource with readWrite '{rw}'" for name, rw in resources.items() if rw != "R"}
    for name, item in _list_items(_section(text, "deviceCommands")):
        rw = _read_write(item)
        if rw is None:
            fail(f"{rel}: deviceCommand '{name}' must have exactly one readWrite")
        operations = [_strip_value(r) for r in re.findall(r"^\s*-\s*deviceResource:\s*(.+)$", item, flags=re.MULTILINE)]
        if not operations:
            fail(f"{rel}: deviceCommand '{name}' has no resourceOperations")
        unknown = [r for r in operations if r not in resources]
        if unknown:
            fail(f"{rel}: deviceCommand '{name}' uses unknown deviceResource(s) {', '.join(unknown)}")
        writable = [r for r in operations if resources[r] != "R"]
        if rw != "R":
            not_read_only[name] = f"command with readWrite '{rw}'"
        elif writable:
            not_read_only[name] = f"command that includes written resource(s) {', '.join(writable)}"
        else:
            read_only.add(name)
    return read_only, not_read_only


def lint_auto_events(devices_file: pathlib.Path, available: dict[str, pathlib.Path]) -> None:
    """Every autoEvent source must exist in the device's profile and be read-only (see CLAUDE.md)."""
    rel = devices_file.relative_to(ROOT)
    text = _strip_comments(devices_file.read_text(encoding="utf-8"))
    devices = _list_items(_section(text, "deviceList"))
    sources_total = len(re.findall(r"\bsourceName:", text))
    if sources_total != sum(len(re.findall(r"\bsourceName:", item)) for _, item in devices):
        fail(f"{rel}: found an autoEvents sourceName outside any device entry")

    for device, item in devices:
        profile = re.search(r"^\s*profileName:\s*(.+)$", item, flags=re.MULTILINE)
        if not profile:
            fail(f"{rel}: device '{device}' has no profileName")
        profile_name = _strip_value(profile.group(1))
        sources = [s.strip("\"'") for s in re.findall(r"sourceName:\s*(\"[^\"]*\"|'[^']*'|[^\s,}#]+)", item)]
        if len(sources) != len(re.findall(r"\binterval:", item)):
            fail(f"{rel}: device '{device}' has autoEvents whose interval/sourceName could not be paired")
        if not sources or profile_name not in available:
            continue  # an unknown profile is reported by lint_profiles
        read_only, not_read_only = _read_only_sources(available[profile_name])
        for source in sources:
            if source in not_read_only:
                fail(
                    f"{rel}: device '{device}' autoEvent source '{source}' is a {not_read_only[source]}; "
                    "autoEvents must only read (see CLAUDE.md)"
                )
            if source not in read_only:
                fail(f"{rel}: device '{device}' autoEvent source '{source}' is not in profile '{profile_name}'")


def lint_addresses(devices_file: pathlib.Path, available: dict[str, pathlib.Path]) -> None:
    """A device whose profile writes {address} must say its own Address.

    The profile marks where the instrument address goes and device-ascii-stream fills it from the
    device's Address. Without it the driver refuses the read, so catch it here, before a deploy.
    """
    rel = devices_file.relative_to(ROOT)
    text = _strip_comments(devices_file.read_text(encoding="utf-8"))
    for device, item in _list_items(_section(text, "deviceList")):
        profile = re.search(r"^\s*profileName:\s*(.+)$", item, flags=re.MULTILINE)
        if not profile or _strip_value(profile.group(1)) not in available:
            continue  # reported by lint_profiles / lint_auto_events
        profile_path = available[_strip_value(profile.group(1))]
        if "{address}" not in _strip_comments(profile_path.read_text(encoding="utf-8")):
            continue
        address = re.search(r"^\s*Address:\s*(.+)$", item, flags=re.MULTILINE)
        if not address or not _strip_value(address.group(1)):
            fail(
                f"{rel}: device '{device}' uses profile {profile_path.relative_to(ROOT)}, which needs "
                "the instrument address; set Address in its protocol properties"
            )


# EdgeX v4 decodes these properties as numbers; a quoted value makes core-metadata reject the whole profile.
NUMERIC_PROPERTIES = ("minimum", "maximum", "scale", "offset", "base", "mask", "shift")
QUOTED_NUMBER_RE = re.compile(rf"^\s*({'|'.join(NUMERIC_PROPERTIES)}):\s*[\"']", flags=re.MULTILINE)


def lint_profile_numbers(path: pathlib.Path) -> None:
    text = path.read_text(encoding="utf-8")
    for match in QUOTED_NUMBER_RE.finditer(text):
        lineno = text.count("\n", 0, match.start()) + 1
        fail(f"{path.relative_to(ROOT)}:{lineno} quotes '{match.group(1)}'; EdgeX needs a number (e.g. 30, not \"30\")")


def lint_profiles() -> None:
    """Catalog (profiles/) + per-site (sites/<site>/profiles/) must resolve every device's profileName."""
    catalog: dict[str, pathlib.Path] = {}
    catalog_files = _profile_files(ROOT / "profiles")
    for path in catalog_files:
        lint_profile_numbers(path)
        name, _ = _read_profile(path)
        _read_only_sources(path)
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
            lint_profile_numbers(path)
            name, _ = _read_profile(path)
            _read_only_sources(path)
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
                tag_values = [_strip_value(v) for v in re.findall(r"^\s*tagName:\s*(.+)$", resources, flags=re.MULTILINE)]
                n_tags = sum(1 for v in tag_values if v)
                if n_resources != n_tags:
                    fail(
                        f"{available[profile].relative_to(ROOT)}: every deviceResource of an EtherNet/IP "
                        f"profile needs a non-empty attributes.tagName ({n_tags} of {n_resources} have one)"
                    )
        lint_auto_events(devices_file, available)
        lint_addresses(devices_file, available)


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
) -> str | None:
    """Run edgex-config-sync validate for one site (ADR-002). Returns runner name or None if unavailable."""
    rel = site_dir.relative_to(ROOT)
    allowed = ",".join(ALLOWED_SERVICES)
    with tempfile.TemporaryDirectory(prefix="edgex-lint-") as tmp:
        profiles_dir = pathlib.Path(tmp) / "profiles"
        profiles_dir.mkdir()
        for src in _profile_files(ROOT / "profiles") + _profile_files(site_dir / "profiles"):
            shutil.copy2(src, profiles_dir / src.name)
        devices_file = site_dir / "devices.yaml"

        config_sync_bin = os.environ.get("CONFIG_SYNC_BIN", "").strip()
        platform_dir = pathlib.Path(os.environ.get("PLATFORM", str(ROOT.parent / "edgex-platform"))).resolve()
        config_sync_src = platform_dir / "config-sync"

        if config_sync_bin:
            env = {
                **os.environ,
                "PROFILES_DIR": str(profiles_dir),
                "DEVICES_FILE": str(devices_file),
                "ALLOWED_SERVICES": allowed,
            }
            proc = subprocess.run([config_sync_bin, "validate"], env=env, capture_output=True, text=True)
            runner = config_sync_bin
        elif shutil.which("go") and (config_sync_src / "go.mod").is_file():
            env = {
                **os.environ,
                "PROFILES_DIR": str(profiles_dir),
                "DEVICES_FILE": str(devices_file),
                "ALLOWED_SERVICES": allowed,
            }
            proc = subprocess.run(
                ["go", "run", ".", "validate"],
                cwd=str(config_sync_src),
                env=env,
                capture_output=True,
                text=True,
            )
            runner = f"go run {config_sync_src.name}"
        elif not skip_docker and shutil.which("docker"):
            image = f"{image_registry()}/edgex-config-sync:{fleet['STACK_VERSION']}"
            inspect = subprocess.run(["docker", "image", "inspect", image], capture_output=True, text=True)
            if inspect.returncode != 0:
                return None
            proc = subprocess.run(
                [
                    "docker", "run", "--rm",
                    "-e", "PROFILES_DIR=/profiles",
                    "-e", "DEVICES_FILE=/config/devices.yaml",
                    "-e", f"ALLOWED_SERVICES={allowed}",
                    "-v", f"{profiles_dir}:/profiles:ro",
                    "-v", f"{devices_file}:/config/devices.yaml:ro",
                    image, "validate",
                ],
                capture_output=True,
                text=True,
            )
            runner = image
        else:
            return None

        if proc.returncode != 0:
            detail = (proc.stderr or proc.stdout).strip()
            fail(f"edgex-config-sync validate ({runner}) failed for {rel}:\n{detail}")
        return runner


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
    lint_sites()
    lint_profiles()
    lint_gateways()

    validated_by: str | None = None
    for devices_file in sorted((ROOT / "sites").rglob("devices.yaml")):
        validated_by = _run_config_sync_validate(devices_file.parent, fleet, skip_docker)
    if validated_by:
        print(f"edgex-config-sync validate: OK (via {validated_by})")
    else:
        print("NOTE: skipped edgex-config-sync validate (no local platform checkout, CONFIG_SYNC_BIN, or local image)")

    if skip_docker:
        print("NOTE: skipped docker compose validation (--no-docker)")
    else:
        for site_env in sorted((ROOT / "sites").rglob("site.env")):
            lint_compose_via_docker(site_env)
    print("edgex-fleet-config lint PASSED (ports, isolation, boundary, site, profile, autoEvents, rules and gateway files valid).")


if __name__ == "__main__":
    main()
