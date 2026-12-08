"""Import the production Compose file and image version from one platform release."""

import argparse
import fcntl
import hashlib
import json
import os
import re
import tarfile
import tempfile
from pathlib import Path


def release_record(version, compose):
    return {"version": version, "compose_sha256": hashlib.sha256(compose).hexdigest()}


def read_release(root):
    """Return the exact bytes that match the receipt, including during an import."""
    fleet_env = (root / "fleet.env").read_bytes()
    compose = (root / "compose.yaml").read_bytes()
    lock = json.loads((root / "stack.lock.json").read_bytes())
    versions = re.findall(rb"^STACK_VERSION=([^\r\n]+)\r?$", fleet_env, re.MULTILINE)
    if len(versions) != 1 or lock != release_record(versions[0].decode(), compose):
        raise ValueError("STACK_VERSION or compose.yaml differs from the imported release; run make import-stack VERSION=X.Y.Z")
    return compose, fleet_env


def archive_file(archive, name):
    members = [m for m in archive if m.name in (name, "./" + name)]
    if len(members) != 1 or not members[0].isfile():
        raise ValueError(f"release must contain exactly one regular {name}")
    return archive.extractfile(members[0]).read()


def import_stack(root, version, path):
    if not re.fullmatch(r"[a-zA-Z0-9_][a-zA-Z0-9_.-]{0,127}", version):
        raise ValueError("supply the release tag with VERSION=X.Y.Z")
    with tarfile.open(path, "r:gz") as archive:
        manifest = archive_file(archive, "manifest.yaml").decode()
        # make bundle reads this same top-level field from the release manifest.
        versions = re.findall(r'^version: *"([^"]+)" *$', manifest, re.MULTILINE)
        if versions != [version]:
            raise ValueError(f"release manifest does not declare version {version!r}")
        compose = archive_file(archive, "compose.yaml")
    if not compose.strip():
        raise ValueError("release compose.yaml is empty")

    # Serialize imports and stage all contents before replacing tracked files.
    directory = os.open(root, os.O_RDONLY)
    try:
        fcntl.flock(directory, fcntl.LOCK_EX)
        env = (root / "fleet.env").read_text()
        env, count = re.subn(r"^STACK_VERSION=.*$", f"STACK_VERSION={version}", env, flags=re.MULTILINE)
        if count != 1:
            raise ValueError("fleet.env must define STACK_VERSION exactly once")
        record = release_record(version, compose)
        lockfile = root / "stack.lock.json"
        if lockfile.exists():
            previous = json.loads(lockfile.read_bytes())
            if isinstance(previous, dict) and previous.get("version") == version and previous != record:
                raise ValueError(f"version {version} was already imported with a different Compose file")
        lock = json.dumps(record, indent=2) + "\n"
        with tempfile.TemporaryDirectory(dir=root) as temp:
            staged = Path(temp)
            (staged / "compose.yaml").write_bytes(compose)
            (staged / "fleet.env").write_text(env)
            (staged / "stack.lock.json").write_text(lock)
            for name in ("compose.yaml", "fleet.env", "stack.lock.json"):
                (staged / name).replace(root / name)
    finally:
        os.close(directory)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    upgrade = commands.add_parser("import", help="import a platform release")
    upgrade.add_argument("version")
    upgrade.add_argument("archive", type=Path)
    render = commands.add_parser("render", help="write checked Compose and environment files into a site bundle")
    render.add_argument("site_env", type=Path)
    render.add_argument("bundle", type=Path)
    args = parser.parse_args()
    root = Path(__file__).resolve().parent.parent
    try:
        if args.command == "import":
            import_stack(root, args.version, args.archive)
            print(f"Imported compose.yaml and STACK_VERSION {args.version} from {args.archive}")
        else:
            compose, fleet_env = read_release(root)
            (args.bundle / "compose.yaml").write_bytes(compose)
            (args.bundle / ".env").write_bytes(fleet_env + b"\n" + args.site_env.read_bytes())
    except (OSError, ValueError, tarfile.TarError, EOFError) as exc:
        parser.exit(1, f"Stack {args.command} failed: {exc}\n")
