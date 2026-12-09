#!/usr/bin/env bash
# Print the registry path the gateways pull the custom images from, for example
#   gitregistry.cnpem.br/<namespace>/edgex-platform
# The images are built and published by the edgex-platform project, which lives in the same
# GitLab namespace as this repository. So the path is: REGISTRY_HOST (fleet.env) + this
# repository's namespace + PLATFORM_REPO (fleet.env). Nothing here names a person or group.
#
# Order of precedence:
#   1. REGISTRY              set by hand, used as is
#   2. CI_PROJECT_NAMESPACE  set by GitLab CI
#   3. the namespace of the "origin" remote of this repository
set -euo pipefail

ROOT=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)

if [[ -n ${REGISTRY:-} ]]; then
  printf '%s\n' "$REGISTRY"
  exit 0
fi

# Read one KEY=value from fleet.env (no shell evaluation of the file).
fleet_value() { sed -n "s/^$1=//p" "$ROOT/fleet.env" | tail -n 1; }
host=$(fleet_value REGISTRY_HOST)
repo=$(fleet_value PLATFORM_REPO)
[[ -n $host && -n $repo ]] || { echo "registry.sh: fleet.env must define REGISTRY_HOST and PLATFORM_REPO" >&2; exit 1; }

namespace=${CI_PROJECT_NAMESPACE:-}
if [[ -z $namespace ]]; then
  url=$(git -C "$ROOT" remote get-url origin 2>/dev/null) || {
    echo "registry.sh: no 'origin' remote; set REGISTRY by hand" >&2
    exit 1
  }
  # Turn the remote URL into "namespace/project", then keep the namespace:
  #   git@gitlab.example:group/sub/project.git        (SSH, scp style)
  #   ssh://git@gitlab.example:2222/group/project.git (SSH, URL style)
  #   https://user:token@gitlab.example/group/project.git
  path=${url%.git}
  case $path in
    *://*) path=${path#*://}; path=${path#*/} ;;  # drop scheme, credentials and host
    *:*)   path=${path#*:} ;;                      # drop "git@host:"
  esac
  path=${path%/}
  [[ $path == */* ]] || { echo "registry.sh: cannot read a namespace from '$url'" >&2; exit 1; }
  namespace=${path%/*}
fi
# Registry paths are lower case even when the project path is not.
printf '%s/%s/%s\n' "$host" "$(printf '%s' "$namespace" | tr '[:upper:]' '[:lower:]')" "$repo"
