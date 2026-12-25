#!/usr/bin/env bash
# Makes a backup now and copies it out of the cluster, to .local/backups/.
source "$(dirname "$0")/lib.sh"

job="postgres-backup-manual-$(date +%s)"
kubectl --namespace shop create job "$job" --from=cronjob/postgres-backup >/dev/null
finished() { kubectl --namespace shop get job "$job" -o 'jsonpath={.status.conditions[*].type}' | grep -E 'Complete|Failed'; }
wait_for 180 "the backup job" finished
[[ "$(finished)" == *Complete* ]] ||
  fail "the backup job did not finish: kubectl --namespace shop logs job/$job"
name="$(kubectl --namespace shop logs "job/$job" | sed -n 's/^saved //p')"

mkdir -p "$local_dir/backups"
kubectl --namespace shop exec postgres-0 -- cat "/backups/$name" >"$local_dir/backups/$name.partial"
mv "$local_dir/backups/$name.partial" "$local_dir/backups/$name"
echo "$name"
