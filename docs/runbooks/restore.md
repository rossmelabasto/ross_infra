# Restore the database

A backup runs every day at 03:17 UTC and the last seven are kept. **Up to 24 hours of data can be lost**: there is no continuous archiving.

1. Which backups are there? `kubectl --namespace shop exec postgres-0 -- ls -lt /backups`, and the ones copied out with `make backup`, in `.local/backups/`.
2. If the current database still answers, save it first: `make backup`.
3. `scripts/restore.sh FILE_NAME`

The script restores into a new database and swaps the names only if everything went well. The old one stays as `shop_before_<time>`. When the result is confirmed, delete it: `DROP DATABASE shop_before_<time>`.

If BackupMissing brought you here, look at the last attempt: `kubectl --namespace shop get jobs`, and `logs` of the failed one.

`make test` restores a backup every time it runs, so the procedure is known to work.
