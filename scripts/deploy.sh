#!/usr/bin/env bash
# Deploy the EdgeX stack to gateways over SSH, one gateway at a time.
#
#   scripts/deploy.sh                      # every gateway in gateways.txt, top to bottom
#   scripts/deploy.sh plant-a/area-packaging/ipc-01 [...]   # only these sites
#   scripts/deploy.sh --render-only [...]  # build .rendered/<site>/ bundles, no SSH (any site under sites/)
#
# Per gateway: preflight (firewall + deploy dir) -> rsync bundle -> docker compose up
# -> re-run edgex-config-sync -> health gates (config-sync OK, every service stays up).
# Stops at the first failing gateway.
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
# secrets.env is never part of the bundle: it is created by hand on the gateway (docs/DADOS.md, "Senhas: o arquivo secrets.env").
BUNDLE_FILES=(compose.yaml app-mqtt-export.yaml app-timescale-export.yaml rules.json devices.yaml .env)

log() { printf '\n==> %s\n' "$*"; }
die() { printf 'ERROR: %s\n' "$*" >&2; exit 1; }

render_only=false
if [[ ${1:-} == --render-only ]]; then
  render_only=true
  shift
fi
for arg in "$@"; do
  [[ $arg == -* ]] && die "unknown option '$arg' (usage: scripts/deploy.sh [--render-only] [site ...])"
done

# Read gateways.txt into "site host" pairs, optionally filtered by the sites given as arguments.
declare -a targets=()
while read -r site host _ || [[ -n ${site:-} ]]; do
  [[ -z $site || $site == \#* ]] && continue
  if (($# == 0)) || printf '%s\n' "$@" | grep -qxF -- "$site"; then
    targets+=("$site $host")
  fi
done <"$ROOT/gateways.txt"
for want in "$@"; do
  if ! printf '%s\n' ${targets[@]+"${targets[@]}"} | cut -d' ' -f1 | grep -qxF -- "$want"; then
    # Rendering needs no host, so any site can be rendered (used by `make` to run a site locally).
    $render_only || die "site '$want' is not listed in gateways.txt"
    targets+=("$want -")
  fi
done
((${#targets[@]} > 0)) || die "no gateways to deploy"

# Registry path of the custom images, computed once for every bundle (fails if it cannot be derived).
registry=$("$ROOT/scripts/registry.sh") || die "cannot work out the image registry (scripts/registry.sh)"

# Build .rendered/<site>/ with exactly the files the gateway runs from.
render_bundle() {
  local site=$1 bundle=$ROOT/.rendered/$1
  [[ -n $site && $site != /* && /$site/ != */../* ]] || die "invalid site path '$site'"
  [[ -f $ROOT/sites/$site/site.env ]] || die "missing sites/$site/site.env"
  [[ -f $ROOT/sites/$site/devices.yaml ]] || die "missing sites/$site/devices.yaml"

  rm -rf "$bundle"
  mkdir -p "$bundle/profiles"
  command cp -f "$ROOT/compose.yaml" "$ROOT/app-mqtt-export.yaml" "$ROOT/app-timescale-export.yaml" "$ROOT/rules.json" "$bundle/"
  command cp -f "$ROOT/sites/$site/devices.yaml" "$bundle/devices.yaml"
  { cat "$ROOT/fleet.env"; printf '\n'; cat "$ROOT/sites/$site/site.env"
    # Image registry path, derived from the GitLab namespace (scripts/registry.sh).
    printf '\nREGISTRY=%s\n' "$registry"; } >"$bundle/.env"
  # profiles/ = fleet catalog + this site's own profiles (lint guarantees no file or name collisions).
  local p
  local -a copied_profiles=()
  shopt -s nullglob
  for p in "$ROOT"/profiles/*.yaml "$ROOT"/profiles/*.yml "$ROOT/sites/$site"/profiles/*.yaml "$ROOT/sites/$site"/profiles/*.yml; do
    if [[ -f $p ]]; then
      command cp -f "$p" "$bundle/profiles/"
      copied_profiles+=("$bundle/profiles/$(basename "$p")")
    fi
  done
  shopt -u nullglob
  chmod 644 "$bundle"/{compose.yaml,app-mqtt-export.yaml,app-timescale-export.yaml,rules.json,devices.yaml}
  if ((${#copied_profiles[@]} > 0)); then
    chmod 644 "${copied_profiles[@]}"
  fi
  chmod 755 "$bundle/profiles"
  chmod 600 "$bundle/.env"

  # Fails if a required variable (REGISTRY, SITE_*) is missing from the merged .env.
  docker compose --project-directory "$bundle" config --quiet \
    || die "compose config is invalid for $site"
}

# Runs on the gateway as root. $1 = deploy dir. Aborts unless IT<->OT forwarding is blocked.
REMOTE_PREFLIGHT=$(cat <<'EOF'
set -euo pipefail
fw_ok=false
if command -v iptables >/dev/null 2>&1; then
  if iptables -S DOCKER-USER 2>/dev/null | grep -E '^-P DOCKER-USER DROP$| -j DROP($| )' >/dev/null \
     || iptables -S FORWARD 2>/dev/null | grep -E '^-P FORWARD DROP$| -j DROP($| )' >/dev/null; then
    fw_ok=true
  fi
elif command -v nft >/dev/null 2>&1; then
  if nft list ruleset 2>/dev/null | grep -E 'hook forward .*policy drop|chain (DOCKER-USER|forward).*drop' >/dev/null; then
    fw_ok=true
  fi
fi
if ! $fw_ok; then
  echo "firewall check failed: no DROP policy/rule in DOCKER-USER or FORWARD (IT<->OT forwarding not blocked)" >&2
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
# Exporters overwrite core-keeper on start (-o), and eKuiper reads rules.json on start;
# recreate them so edits to bind-mounted config files take effect.
docker compose up -d --no-deps --force-recreate app-mqtt-export
for opt in app-timescale-export rules-engine; do
  if docker compose config --services | grep -x "$opt" >/dev/null; then
    docker compose up -d --no-deps --force-recreate "$opt"
  fi
done

# edgex-config-sync reconciles devices.yaml into core-metadata; run it synchronously (profile "sync").
echo "running edgex-config-sync..."
docker compose --profile sync run --rm --no-deps edgex-config-sync
echo "edgex-config-sync: OK"

# Verify one-shot common-config-bootstrapper completed cleanly.
boot_state=$(docker inspect -f '{{.State.Status}}:{{.State.ExitCode}}' edgex-core-common-config-bootstrapper)
if [[ $boot_state != exited:0 ]]; then
  docker logs --tail 30 edgex-core-common-config-bootstrapper >&2 || true
  echo "edgex-core-common-config-bootstrapper did not exit cleanly ($boot_state)" >&2
  exit 1
fi

# Every long-running service must be running (and healthy if it defines a healthcheck) and must not
# restart during a 15 s window. One-shot services exit by design and are skipped.
snapshot() {
  docker compose ps -a -q | xargs -r docker inspect -f '{{.Name}} {{.State.Status}} {{if .State.Health}}{{.State.Health.Status}}{{else}}none{{end}} {{.RestartCount}}' \
    | sed 's#^/##' | grep -vE '^(edgex-config-sync|edgex-core-common-config-bootstrapper) ' | sort
}
echo "checking that every service stays up..."
before=$(snapshot)
[[ -n $before ]] || { echo "no running EdgeX containers found" >&2; exit 1; }
sleep 15
after=$(snapshot)
# Joined line: name status_before health_before restarts_before status_after health_after restarts_after
bad=$(join -a1 -a2 -e MISSING -o 0,1.2,1.3,1.4,2.2,2.3,2.4 <(echo "$before") <(echo "$after") \
  | awk '$5 != "running" || ($6 != "none" && $6 != "healthy") || $7 != $4 {print $1}')
if [[ -n $bad ]]; then
  for c in $bad; do
    echo "--- $c is not running steadily (now: $(grep "^$c " <<<"$after" | cut -d' ' -f2-), before: $(grep "^$c " <<<"$before" | cut -d' ' -f2-))" >&2
    docker logs --tail 30 "$c" >&2 || true
  done
  exit 1
fi
echo "all services: OK"
EOF
)

deploy_gateway() {
  local site=$1 host=$2
  local target=${SSH_USER:+$SSH_USER@}$host
  local rsync_path=${REMOTE_SUDO:+$REMOTE_SUDO }rsync
  local quoted_dir
  printf -v quoted_dir '%q' "$DEPLOY_DIR"

  # Explicit `|| return 1`: set -e is suspended inside a function called from `... || die`.
  log "[$site] preflight on $target"
  ssh "$target" "$REMOTE_SUDO bash -s -- $quoted_dir" <<<"$REMOTE_PREFLIGHT" || return 1

  log "[$site] copying bundle to $target:$DEPLOY_DIR"
  (cd "$ROOT/.rendered/$site" && rsync -rtps --itemize-changes --rsync-path="$rsync_path" \
    "${BUNDLE_FILES[@]}" "$target:$DEPLOY_DIR/") || return 1
  # --delete only inside profiles/, so a profile removed from the repo also leaves the gateway.
  rsync -rtps --delete --itemize-changes --rsync-path="$rsync_path" \
    "$ROOT/.rendered/$site/profiles/" "$target:$DEPLOY_DIR/profiles/" || return 1

  log "[$site] starting stack and running health gates"
  ssh "$target" "$REMOTE_SUDO bash -s -- $quoted_dir" <<<"$REMOTE_UP" || return 1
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
