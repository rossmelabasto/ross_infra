#!/usr/bin/env bash
# Deletes the cluster with its data, secrets and certificates.
source "$(dirname "$0")/lib.sh"

k3d cluster delete "$cluster"
rm -rf "$KUBECONFIG" "$local_dir/tls"
