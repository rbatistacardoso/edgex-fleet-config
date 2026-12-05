#!/usr/bin/env python3
"""Import a released edge stack into stacks/<version>/ (write-once).

Usage:
  python3 tools/import_stack.py ../edgex-platform/stack            # a checkout at the release tag
  python3 tools/import_stack.py dist/edge-stack-2.1.0.tar.gz       # the release bundle

The stack is copied verbatim: it is authored and tested in edgex-platform, never edited here.
"""

from __future__ import annotations

import pathlib
import shutil
import sys
import tarfile
import tempfile

from fleetlib import ROOT, read_yaml


def main() -> int:
    if len(sys.argv) != 2:
        print(__doc__, file=sys.stderr)
        return 2
    src = pathlib.Path(sys.argv[1]).resolve()

    with tempfile.TemporaryDirectory() as tmp:
        if src.is_file() and src.name.endswith((".tar.gz", ".tgz")):
            with tarfile.open(src) as tar:
                tar.extractall(tmp, filter="data")
            src = pathlib.Path(tmp)
        manifest = read_yaml(src / "manifest.yaml") if (src / "manifest.yaml").exists() else None
        if not isinstance(manifest, dict) or not manifest.get("version"):
            print(f"ERROR: {src} has no manifest.yaml with a version", file=sys.stderr)
            return 1
        version = str(manifest["version"])
        dest = ROOT / "stacks" / version
        if dest.exists():
            print(f"ERROR: stacks/{version} already exists; releases are immutable. "
                  "Cut a new version in edgex-platform instead.", file=sys.stderr)
            return 1
        shutil.copytree(src, dest, ignore=shutil.ignore_patterns(".git", "*.example"))

    print(f"Imported stack {version} into stacks/{version}/")
    print(f"Next: set stack_version: \"{version}\" in fleet.yml, run tools/lint.py, deploy")
    return 0


if __name__ == "__main__":
    sys.exit(main())
