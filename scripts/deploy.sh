#!/usr/bin/env bash
# Deploy the EdgeX stack to gateways over SSH, one gateway at a time.
#
#   scripts/deploy.sh                      # every gateway in gateways.txt, top to bottom
#   scripts/deploy.sh plant-a/area-packaging/ipc-01 [...]   # only these sites
#   scripts/deploy.sh --render-only [...]  # build .rendered/<site>/ bundles, no SSH
#
# Per gateway: preflight (firewall + deploy dir) -> rsync bundle -> docker compose up
# -> re-run edgex-config-sync -> health gates. Stops at the first failing gateway.
#
# Environment:
#   SSH_USER     remote user (default: your SSH config / current user)
#   REMOTE_SUDO  command prefix for privileged remote steps (default: "sudo"; set "" when SSH_USER is root)
#   DEPLOY_DIR   remote deploy directory (default: /opt/edgex)
set -euo pipefail

ROOT=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
DEPLOY_DIR=${DEPLOY_DIR:-/opt/edgex}
REMOTE_SUDO=${REMOTE_SUDO-sudo}
SSH_USER=${SSH_USER:-}
BUNDLE_FILES=(compose.yaml app-mqtt-export.yaml devices.yaml .env)

log() { printf '\n==> %s\n' "$*"; }
die() { printf 'ERROR: %s\n' "$*" >&2; exit 1; }

render_only=false
if [[ ${1:-} == --render-only ]]; then
  render_only=true
  shift
fi

# Read gateways.txt into "site host" pairs, optionally filtered by the sites given as arguments.
declare -a targets=()
while read -r site host _; do
  [[ -z $site || $site == \#* ]] && continue
  if (($# == 0)) || printf '%s\n' "$@" | grep -qxF "$site"; then
    targets+=("$site $host")
  fi
done <"$ROOT/gateways.txt"
for want in "$@"; do
  printf '%s\n' "${targets[@]}" | cut -d' ' -f1 | grep -qxF "$want" || die "site '$want' is not listed in gateways.txt"
done
((${#targets[@]} > 0)) || die "no gateways to deploy"

# Build .rendered/<site>/ with exactly the files the gateway runs from.
render_bundle() {
  local site=$1 bundle=$ROOT/.rendered/$1
  [[ -f $ROOT/sites/$site/site.env ]] || die "missing sites/$site/site.env"
  [[ -f $ROOT/sites/$site/devices.yaml ]] || die "missing sites/$site/devices.yaml"

  rm -rf "$bundle"
  mkdir -p "$bundle/profiles"
  command cp -f "$ROOT/compose.yaml" "$ROOT/app-mqtt-export.yaml" "$bundle/"
  command cp -f "$ROOT/sites/$site/devices.yaml" "$bundle/devices.yaml"
  cat "$ROOT/fleet.env" "$ROOT/sites/$site/site.env" >"$bundle/.env"
  # profiles/ = fleet catalog + this site's own profiles (lint guarantees no file or name collisions).
  local p
  for p in "$ROOT"/profiles/*.y*ml "$ROOT/sites/$site"/profiles/*.y*ml; do
    [[ -f $p ]] && command cp -f "$p" "$bundle/profiles/"
  done
  chmod 644 "$bundle"/{compose.yaml,app-mqtt-export.yaml,devices.yaml} "$bundle"/profiles/*
  chmod 755 "$bundle/profiles"
  chmod 600 "$bundle/.env"

  # Fails if a required variable (REGISTRY, SITE_*) is missing from the merged .env.
  docker compose --project-directory "$bundle" config --quiet \
    || die "compose config is invalid for $site"
}

# Runs on the gateway as root. $1 = deploy dir. Aborts unless IT<->OT forwarding is blocked.
REMOTE_PREFLIGHT=$(cat <<'EOF'
set -euo pipefail
if ! { iptables -S DOCKER-USER 2>/dev/null | grep -q DROP || iptables -S FORWARD | grep -q DROP; }; then
  echo "firewall check failed: no DROP rule in DOCKER-USER or FORWARD (IT<->OT forwarding not blocked)" >&2
  exit 1
fi
install -d -m 0750 "$1"
EOF
)

# Runs on the gateway as root. $1 = deploy dir.
REMOTE_UP=$(cat <<'EOF'
set -euo pipefail
cd "$1"
docker compose up -d --pull missing --remove-orphans
# edgex-config-sync reconciles devices.yaml into core-metadata; it is idempotent, so always re-run it.
docker compose up -d --no-deps --force-recreate edgex-config-sync

echo "waiting for edgex-config-sync to finish..."
for _ in $(seq 30); do
  state=$(docker inspect -f '{{.State.Status}}:{{.State.ExitCode}}' edgex-config-sync)
  case $state in
    exited:0) echo "edgex-config-sync: OK"; break ;;
    exited:*) docker logs --tail 50 edgex-config-sync >&2; echo "edgex-config-sync failed ($state)" >&2; exit 1 ;;
  esac
  sleep 4
done
[[ $state == exited:0 ]] || { docker logs --tail 50 edgex-config-sync >&2; echo "edgex-config-sync timed out ($state)" >&2; exit 1; }

echo "waiting for core-metadata ping..."
for _ in $(seq 10); do
  if curl -fsS -o /dev/null http://127.0.0.1:59881/api/v3/ping; then echo "core-metadata: OK"; exit 0; fi
  sleep 3
done
echo "core-metadata did not answer /api/v3/ping on 127.0.0.1:59881" >&2
exit 1
EOF
)

deploy_gateway() {
  local site=$1 host=$2
  local target=${SSH_USER:+$SSH_USER@}$host
  local rsync_path=${REMOTE_SUDO:+$REMOTE_SUDO }rsync

  # Explicit `|| return 1`: set -e is suspended inside a function called from `... || die`.
  log "[$site] preflight on $target"
  ssh "$target" "$REMOTE_SUDO bash -s -- '$DEPLOY_DIR'" <<<"$REMOTE_PREFLIGHT" || return 1

  log "[$site] copying bundle to $target:$DEPLOY_DIR"
  (cd "$ROOT/.rendered/$site" && rsync -rtp --itemize-changes --rsync-path="$rsync_path" \
    "${BUNDLE_FILES[@]}" "$target:$DEPLOY_DIR/") || return 1
  # --delete only inside profiles/, so a profile removed from the repo also leaves the gateway.
  rsync -rtp --delete --itemize-changes --rsync-path="$rsync_path" \
    "$ROOT/.rendered/$site/profiles/" "$target:$DEPLOY_DIR/profiles/" || return 1

  log "[$site] starting stack and running health gates"
  ssh "$target" "$REMOTE_SUDO bash -s -- '$DEPLOY_DIR'" <<<"$REMOTE_UP" || return 1
}

log "linting fleet config"
python3 "$ROOT/scripts/lint_fleet.py"

for entry in "${targets[@]}"; do
  read -r site host <<<"$entry"
  log "[$site] rendering bundle"
  render_bundle "$site"
  if $render_only; then
    echo "rendered: .rendered/$site/"
    continue
  fi
  deploy_gateway "$site" "$host" || die "[$site] deploy failed; stopping rollout (remaining gateways untouched)"
  log "[$site] deployed"
done
