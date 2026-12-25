#!/usr/bin/env bash
# Releases an image: migrations first, then a rolling update, and back to the previous one if it fails.
# Usage: [IMAGE=name:tag] deploy.sh [extra helm arguments]
source "$(dirname "$0")/lib.sh"

step "Release $image"
helm upgrade shop "$root/kubernetes/charts/shop" \
  --install \
  --namespace shop \
  --values "$values" \
  --set-string "image.repository=${image%:*},image.tag=${image##*:}" \
  --rollback-on-failure \
  --timeout "${DEPLOY_TIMEOUT:-4m}" \
  "$@"

[[ -n ${SKIP_SMOKE:-} ]] && exit 0

# Probes ask each pod by its address. This asks as a user does: public name, TLS and ingress.
step "Checking $url$smoke_path"
for _ in 1 2 3 4 5 6 7 8 9 10; do
  if ! fetch --fail --output /dev/null "$url$smoke_path"; then
    helm rollback shop --namespace shop --wait --timeout 4m || true
    fail "the release does not answer to users, and the previous one is back"
  fi
done
echo "ten answers without an error"
