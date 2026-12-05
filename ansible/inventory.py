#!/usr/bin/env python3
"""Ansible dynamic inventory built from gateways/*/gateway.yml.

One group, edgex_gateways. Each host gets: ansible_host, gateway_id, gateway_dir,
topic_root, ot_networks. Fleet-wide settings come from fleet.yml (loaded by the playbook).
"""

from __future__ import annotations

import json
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent / "tools"))
from fleetlib import FleetError, gateway_dirs, load_gateway  # noqa: E402


def build() -> dict:
    inv: dict = {"_meta": {"hostvars": {}}, "edgex_gateways": {"hosts": []}}
    for path in gateway_dirs():
        gw = load_gateway(path)
        inv["edgex_gateways"]["hosts"].append(gw["id"])
        inv["_meta"]["hostvars"][gw["id"]] = {
            "ansible_host": gw.get("mgmt_ip"),
            "gateway_id": gw["id"],
            "gateway_dir": gw["dir"],
            "topic_root": gw.get("topic_root"),
            "ot_networks": gw.get("ot_networks", []),
        }
    return inv


def main() -> int:
    if len(sys.argv) > 1 and sys.argv[1] == "--host":
        print("{}")  # hostvars are delivered through _meta
        return 0
    try:
        print(json.dumps(build(), indent=2))
    except FleetError as exc:
        print(f"inventory error: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
