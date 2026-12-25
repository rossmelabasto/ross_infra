# Errors or slowness are spending the budget

Users see errors, or pages that take more than half a second.

1. Did something change? `helm history shop --namespace shop`. If the problem started with the last release, go back first and investigate later: `helm rollback shop --namespace shop --wait`.
2. Is another alert firing? DatabaseDown, ServiceDown and NodeDown explain this one. Follow their runbook.
3. Errors: open the application log in Grafana (`make grafana`) and follow a line to its trace.
4. Slowness: in the trace, see whether the time goes to the application or to the database. Then look at what the database is doing:

   ```bash
   kubectl --namespace shop exec postgres-0 -- psql -U postgres -d shop -c \
     "SELECT pid, now() - query_start AS running, wait_event_type, state, left(query, 80) AS query
      FROM pg_stat_activity WHERE datname = 'shop' AND state <> 'idle' ORDER BY query_start"
   ```

   `wait_event_type = Lock` means that another session holds a lock. To see which: `SELECT pid, pg_blocking_pids(pid) FROM pg_stat_activity WHERE cardinality(pg_blocking_pids(pid)) > 0`. End it with `SELECT pg_terminate_backend(PID)`.

The fast alert clears by itself about five minutes after the errors stop, because its short window lasts that long.
