# No replicas, or fewer than asked for

With ServiceDown users get 503. With ReplicasMissing they notice nothing yet, but the next failure will show.

1. What state are the pods in? `kubectl --namespace shop get pods --output wide`
2. By state:
   - **Running, not ready**: readiness checks the database. `kubectl --namespace shop describe pod POD` shows the answer of `/readyz`. If the database is down, follow [database-down.md](database-down.md).
   - **Running, not ready, and the database is fine**: requests may be using every worker thread, and then the probes do not get an answer either. See slowness in [slo-burn.md](slo-burn.md).
   - **CrashLoopBackOff**: `kubectl --namespace shop logs POD --previous`. If it started with a release, follow [bad-release.md](bad-release.md).
   - **OOMKilled** in `describe`: it reached its memory limit. Compare with the memory panel in Grafana before raising it.
   - **Pending**: `describe` says why, usually no memory left to request, or a node down.
3. TargetDown with healthy pods points to monitoring: a network policy, or the token in the `scrape-tokens` secret.
