#!/usr/bin/env bash
# Installs pinned release binaries. The checksums are the ones each project publishes.
# Usage: install-tools.sh [tool...]   (default: all)
set -euo pipefail

dest="${TOOLS_DIR:-$HOME/.local/bin}"
tmp="$(mktemp -d)"
trap 'rm -rf "$tmp"' EXIT
mkdir -p "$dest"

github=https://github.com
# name | sha256 | url | path of the binary inside the archive (empty: the download is the binary)
tools="
tofu|a3abfbe70027d0fe860b3c47d8fb4cdc7c306a74cc7ffaf1761cd7a99234088f|$github/opentofu/opentofu/releases/download/v1.13.13/tofu_1.13.13_linux_amd64.tar.gz|tofu
terraform|c020da3e2b9e6ab1484119034bfe4233aa2b1669fc10e2455edded020ccd0510|https://releases.hashicorp.com/terraform/1.17.3/terraform_1.17.3_linux_amd64.zip|terraform
tflint|22be11cadc25cd02401e94c0ccc91aa63467debb8485c2a755d98f4c0a9d1e2e|$github/terraform-linters/tflint/releases/download/v0.66.0/tflint_linux_amd64.zip|tflint
trivy|c9504e6ff8184b91e8e7266c84ad8538f76347f1e5488e07cb083855883cd9a6|$github/aquasecurity/trivy/releases/download/v0.77.0/trivy_0.77.0_Linux-64bit.tar.gz|trivy
k3d|06d8f25bc3a971c4eb29e0ff08429b180402db0f4dec838c9eac427e296800a0|$github/k3d-io/k3d/releases/download/v5.9.0/k3d-linux-amd64|
kubectl|dbb78632a3ce9f64c5dbe98bf4200d3063ef67f806745cdf95caf0e1497f4ca8|https://dl.k8s.io/release/v1.37.4/bin/linux/amd64/kubectl|
helm|6cdf79e68da335e67f615c89c9ff090ff4733dbfef5ee8fd5f93ffbdd7460656|https://get.helm.sh/helm-v4.3.3-linux-amd64.tar.gz|linux-amd64/helm
kubeconform|9bc2bffbf71f261128533edaf912153948b7ff238f9a531ae6d34466ec287883|$github/yannh/kubeconform/releases/download/v0.8.0/kubeconform-linux-amd64.tar.gz|kubeconform
actionlint|8aca8db96f1b94770f1b0d72b6dddcb1ebb8123cb3712530b08cc387b349a3d8|$github/rhysd/actionlint/releases/download/v1.7.12/actionlint_1.7.12_linux_amd64.tar.gz|actionlint
shellcheck|11b3672390576d2dc9d7172d52d51a90f917100b07e0f840a1a96bcc6bc9294e|$github/koalaman/shellcheck/releases/download/v0.12.0/shellcheck-v0.12.0.linux.x86_64.tar.gz|shellcheck-v0.12.0/shellcheck
ruff|eb8f0373b712c82e328f85665d1db98ca3442c7e3a7bf6ba64bc9cbaaf94d5d5|$github/astral-sh/ruff/releases/download/0.17.8/ruff-x86_64-unknown-linux-gnu.tar.gz|ruff-x86_64-unknown-linux-gnu/ruff
"

while IFS='|' read -r name sha url member; do
  [[ -z $name ]] && continue
  [[ $# -gt 0 && " $* " != *" $name "* ]] && continue
  file="$tmp/${url##*/}"
  curl -fsSL --retry 3 -o "$file" "$url"
  echo "$sha  $file" | sha256sum --check --quiet
  out="$tmp/$name.d"
  mkdir "$out"
  case "$file" in
    *.tar.gz) tar -xzf "$file" -C "$out" ;;
    *.zip) unzip -q "$file" -d "$out" ;;
    *) member="$name"; mv "$file" "$out/$name" ;;
  esac
  install -m 0755 "$out/$member" "$dest/$name"
  echo "installed $name in $dest"
done <<<"$tools"
