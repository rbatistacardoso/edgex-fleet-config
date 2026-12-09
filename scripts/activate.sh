#!/usr/bin/env bash
# Start a rendered gateway bundle, or repeat just the equipment registration.
set -euo pipefail
cd "$(dirname "$0")"
unset STACK_VERSION  # Use the image version imported with this bundle.

case "${1:-up}" in
  up)
    docker compose up -d --pull missing --remove-orphans
    # Exporters and the rules engine read their mounted settings at startup.
    docker compose up -d --no-deps --force-recreate app-mqtt-export
    services=$(docker compose config --services)
    for service in app-timescale-export rules-engine; do
      if grep -Fxq "$service" <<<"$services"; then
        docker compose up -d --no-deps --force-recreate "$service"
      fi
    done
    ;;
  sync) ;;
  *) echo "usage: $0 [up|sync]" >&2; exit 2 ;;
esac

docker compose --profile sync run --rm --no-deps edgex-config-sync
echo "edgex-config-sync: OK"
