#!/usr/bin/env bash
# Checks what the manifests promise against the running cluster.
source "$(dirname "$0")/lib.sh"

path="$smoke_path"
shop() { kubectl --namespace shop "$@"; }
answers() { fetch --fail --output /dev/null "$url$path"; }
# The same rows give the same hash. pg_dump writes a random \restrict token that has to go.
database_hash() {
  shop exec postgres-0 -- pg_dump --username=postgres --dbname=shop |
    grep -vE '^(--|\\(un)?restrict)' | sha256sum
}
proxy() { kubectl get --raw "/api/v1/namespaces/observability/services/$1/proxy/$2"; }

step "The shop answers over TLS"
wait_for 60 "a page" answers
for _ in 1 2 3 4 5; do fetch --fail --output /dev/null "$url$path"; done
if curl --silent --output /dev/null "$url/" --max-time 5; then
  fail "the certificate was accepted without its authority"
fi
echo "it answers, with a certificate checked against the local authority"

step "Pod Security rejects a privileged pod"
if shop run privileged --image=postgres:17-alpine --privileged --restart=Never 2>/dev/null; then
  fail "the shop namespace accepted a privileged pod"
fi
echo "rejected"

# Runs a pod with the given name label, and tries to open a connection to PostgreSQL.
can_reach_postgres() {
  local name="netpol-$1" phase
  shop delete pod "$name" --ignore-not-found --wait >/dev/null
  shop apply -f - >/dev/null <<YAML
apiVersion: v1
kind: Pod
metadata:
  name: $name
  labels: { app.kubernetes.io/name: "$1", app.kubernetes.io/instance: "$2" }
spec:
  restartPolicy: Never
  automountServiceAccountToken: false
  securityContext: { runAsNonRoot: true, runAsUser: 70, seccompProfile: { type: RuntimeDefault } }
  containers:
    - name: probe
      image: postgres:17-alpine
      # Policies reach a new pod a moment after it starts, so the first attempts do not count.
      command: [sh, -c, "sleep 5; pg_isready --host=postgres.shop.svc.cluster.local --timeout=5"]
      securityContext: { allowPrivilegeEscalation: false, capabilities: { drop: [ALL] } }
YAML
  wait_for 90 "the network test" sh -c \
    "kubectl --namespace shop get pod $name -o 'jsonpath={.status.phase}' | grep -qE 'Succeeded|Failed'"
  phase="$(shop get pod "$name" -o 'jsonpath={.status.phase}')"
  shop delete pod "$name" --wait=false >/dev/null
  [[ $phase == Succeeded ]]
}

step "Network policies are enforced"
can_reach_postgres shop shop || fail "a pod of the shop cannot reach PostgreSQL"
echo "a pod labelled as the shop reaches PostgreSQL"
if can_reach_postgres stranger none; then fail "any pod can reach PostgreSQL"; fi
echo "any other pod does not"

step "Backup and restore"
before="$(database_hash)"
started=$SECONDS
backup="$("$root/scripts/backup.sh")"
echo "backup in $((SECONDS - started)) s: $backup"
shop exec postgres-0 -- psql --username=postgres --quiet --command='DROP DATABASE shop WITH (FORCE)'
wait_for 60 "the shop to notice" sh -c "! curl --silent --fail --cacert '$ca' --max-time 5 --output /dev/null '$url/readyz'"
echo "database dropped, /readyz fails"
started=$SECONDS
"$root/scripts/restore.sh" "$backup"
[[ "$(database_hash)" == "$before" ]] || fail "the restored database is different"
wait_for 60 "the shop to come back" answers
echo "same contents, and serving again $((SECONDS - started)) s after starting the restore"

step "Metrics, logs and traces arrive"
wait_for 60 "every Prometheus target" sh -c "kubectl get --raw \
  '/api/v1/namespaces/observability/services/prometheus:9090/proxy/api/v1/query?query=count(up==0)%20or%20vector(0)' |
  jq --exit-status '.data.result[0].value[1] == \"0\"'"
proxy prometheus:9090 'api/v1/query?query=sum%20by%20(job)(up)' |
  jq --raw-output '.data.result[] | "\(.metric.job): \(.value[1]) up"'
log_lines() {
  proxy loki:3100 'loki/api/v1/query_range?query=%7Bk8s_namespace_name%3D%22shop%22%7D&limit=20' |
    jq --exit-status '[.data.result[].values[]] | length | select(. > 0)'
}
traced() {
  proxy tempo:3200 api/v2/search/tag/resource.service.name/values |
    jq --compact-output --exit-status '[.tagValues[].value] | sort | select(index("traefik"))'
}
wait_for 60 "logs in Loki" log_lines
echo "logs: $(log_lines) lines read back"
wait_for 60 "traces in Tempo" traced
echo "traces from: $(traced)"

echo
echo "All checks passed."
