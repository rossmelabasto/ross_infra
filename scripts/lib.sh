# shellcheck shell=bash disable=SC2034
# Shared by the scripts of the cluster. Everything it creates outside Docker is in .local/.
set -euo pipefail

root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
local_dir="$root/.local"
cluster=ross-infra
host=shop.localhost
url="https://$host:18443"
ca="$local_dir/tls/ca.crt"
image="${IMAGE:-ross-infra/stand-in:1}"
# A public page.
smoke_path="${SMOKE_PATH:-/}"
# kubernetes/values/ has one file per image, with the name of the image.
image_name="${image%:*}"
values="$root/kubernetes/values/${image_name##*/}.yaml"

# Never the user's own kubeconfig: these scripts delete things.
export KUBECONFIG="$local_dir/kubeconfig"

step() { printf '\n== %s\n' "$*"; }

fail() {
  echo "FAIL: $*" >&2
  exit 1
}

fetch() { curl --silent --cacert "$ca" --max-time 5 "$@"; }

wait_for() { # seconds, description, command...
  local limit=$((SECONDS + $1)) what="$2"
  shift 2
  until "$@" >/dev/null 2>&1; do
    ((SECONDS < limit)) || fail "timed out waiting for $what"
    sleep 1
  done
}
