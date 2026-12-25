#!/usr/bin/env bash
# Downloads what is missing from the local Docker cache.
set -euo pipefail
cd "$(dirname "$0")/.."

grep -v '^#' kubernetes/images.txt | cat - <(printf "%s\n" docker.io/rancher/k3s:v1.37.4-k3s1 ghcr.io/k3d-io/k3d-tools:5.9.0) |
  while read -r image; do
    docker image inspect "$image" >/dev/null 2>&1 || docker pull --quiet "$image" </dev/null
  done
