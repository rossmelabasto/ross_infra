#!/usr/bin/env bash
# Restores a backup next to the current database and then swaps them, so a bad backup breaks nothing.
# The replaced database stays as shop_before_<time>. Usage: restore.sh FILE_NAME
source "$(dirname "$0")/lib.sh"

name="${1:?Usage: restore.sh FILE_NAME (see .local/backups/)}"
stamp="$(date -u +%Y%m%d%H%M%S)"

in_postgres() { kubectl --namespace shop exec -i postgres-0 -- "$@"; }
sql() { in_postgres psql --username=postgres --quiet --no-align --tuples-only --set=ON_ERROR_STOP=1 "$@"; }

if ! in_postgres test -f "/backups/$name"; then
  [[ -f "$local_dir/backups/$name" ]] || fail "there is no backup named $name"
  file="/tmp/$name"
  # In the container /tmp is small on purpose: large copies should go through the backups volume.
  in_postgres sh -c "cat >'$file'" <"$local_dir/backups/$name"
else
  file="/backups/$name"
fi

sql --command="CREATE DATABASE shop_restored OWNER shop"
in_postgres pg_restore --username=postgres --dbname=shop_restored --role=shop --no-owner \
  --exit-on-error --single-transaction "$file"

if [[ "$(sql --command="SELECT 1 FROM pg_database WHERE datname = 'shop'")" == 1 ]]; then
  sql --command="ALTER DATABASE shop ALLOW_CONNECTIONS false" \
    --command="SELECT count(pg_terminate_backend(pid)) FROM pg_stat_activity WHERE datname = 'shop'" \
    --command="ALTER DATABASE shop RENAME TO shop_before_$stamp" >/dev/null
fi
sql --command="ALTER DATABASE shop_restored RENAME TO shop" \
  --command="REVOKE CONNECT ON DATABASE shop FROM PUBLIC"
[[ $file == /tmp/* ]] && in_postgres rm "$file"
echo "restored $name"
