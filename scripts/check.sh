#!/usr/bin/env bash
# Every check that needs no cluster. CI runs this same file.
source "$(dirname "$0")/lib.sh"
cd "$root"
export TF_VAR_state_passphrase=only-for-tests-0000

step "Scripts"
shellcheck --external-sources --source-path=scripts scripts/*.sh cloudflare/tests/import.sh kubernetes/postgres/init-app-role.sh
actionlint
ruff check .
ruff format --check .
python3 -m unittest discover --start-directory scripts/tests

step "OpenTofu"
tofu -chdir=cloudflare fmt -check -recursive
[[ -d cloudflare/.terraform/providers ]] || tofu -chdir=cloudflare init -backend=false -input=false >/dev/null
tofu -chdir=cloudflare validate
tofu -chdir=cloudflare test
tflint --chdir=cloudflare
trivy config --quiet --exit-code 1 cloudflare

step "Manifests"
render="$(mktemp -d)"
trap 'rm -rf "$render"' EXIT
helm lint --strict --quiet kubernetes/charts/shop
for file in kubernetes/values/*.yaml; do
  helm template shop kubernetes/charts/shop --namespace shop --values "$file" >"$render/shop-$(basename "$file")"
done
kubectl kustomize kubernetes/postgres >"$render/postgres.yaml"
kubectl kustomize observability >"$render/observability.yaml"
cp kubernetes/platform/*.yaml "$render"
# The Traefik and k3s types have no published schema for this tool.
kubeconform -strict -summary -kubernetes-version 1.37.4 \
  -skip HelmChartConfig,Middleware,ServersTransport "$render"
trivy config --quiet --severity HIGH,CRITICAL --exit-code 1 --ignorefile .trivyignore.yaml "$render"
python3 -m unittest discover --start-directory kubernetes/tests

step "Alert rules"
docker run --rm --volume "$root/observability/prometheus:/rules:ro" --entrypoint promtool \
  "$(grep -o 'docker.io/prom/prometheus:.*' kubernetes/images.txt)" \
  test rules /rules/tests/slo.yml /rules/tests/causes.yml

step "Runbooks"
grep -ho 'docs/runbooks/.*\.md' observability/prometheus/alerts.rules.yml | sort -u | while read -r file; do
  [[ -f $file ]] || fail "an alert points to $file, which does not exist"
done
echo "every alert has one"
