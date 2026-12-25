#!/usr/bin/env bash
# Creates the cluster and everything in it. Usage: [IMAGE=name:tag] up.sh
source "$(dirname "$0")/lib.sh"

mkdir -p "$local_dir"
chmod 700 "$local_dir"

if k3d cluster get "$cluster" >/dev/null 2>&1; then
  fail "the cluster exists already: use make deploy, or make down first"
fi

step "Images"
"$root/scripts/pull-images.sh"
if [[ $image == ross-infra/stand-in:* ]]; then
  docker build --quiet --tag "$image" "$root/kubernetes/stand-in"
fi
docker image inspect "$image" >/dev/null || fail "$image is not in the local Docker cache"

step "Cluster"
(cd "$root/kubernetes" && k3d cluster create --config cluster.yaml)
k3d kubeconfig get "$cluster" >"$KUBECONFIG"
chmod 600 "$KUBECONFIG"
mapfile -t images < <(grep -v '^#' "$root/kubernetes/images.txt")
for node in server-0 agent-0; do
  # Not "k3d image import": it wants every platform of an image, and Docker only has this one.
  docker save --platform linux/amd64 "${images[@]}" "$image" |
    docker exec --interactive "k3d-$cluster-$node" ctr --namespace k8s.io images import - >/dev/null
done

step "DNS on the server node"
# k3s runs one copy, on any node. On the agent, losing that node would also take down DNS for the other.
kubectl --namespace kube-system patch deployment coredns --patch \
  '{"spec":{"template":{"spec":{"nodeSelector":{"node-role.kubernetes.io/control-plane":"true"}}}}}'

step "Namespaces and network policies"
kubectl apply -f "$root/kubernetes/platform/namespaces.yaml"
kubectl apply -f "$root/kubernetes/platform/network-policies.yaml"

step "Secrets and certificate"
"$root/scripts/create-secrets.sh"

step "Observability"
kubectl apply -k "$root/observability"

step "PostgreSQL"
kubectl apply -k "$root/kubernetes/postgres"
kubectl --namespace shop rollout status statefulset/postgres --timeout=180s

step "Ingress controller"
wait_for 180 "Traefik" kubectl wait --for=condition=Established crd/middlewares.traefik.io --timeout=1s
wait_for 180 "Traefik" kubectl --namespace kube-system get deployment traefik
kubectl --namespace kube-system rollout status deployment/traefik --timeout=180s

"$root/scripts/deploy.sh"

step "Waiting for observability"
for workload in deployment/prometheus deployment/loki deployment/tempo deployment/grafana deployment/kube-state-metrics; do
  kubectl --namespace observability rollout status "$workload" --timeout=180s
done
kubectl --namespace telemetry rollout status daemonset/otel-collector --timeout=120s

echo
echo "The shop answers at $url (certificate authority in .local/tls/ca.crt)."
