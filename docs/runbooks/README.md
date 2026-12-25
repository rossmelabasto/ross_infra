# Runbooks

One per kind of alert. Each starts with what users see, then how to tell the cause, then what to do. All commands need `export KUBECONFIG=$PWD/.local/kubeconfig` from the root of the repository.

| Alert | Runbook |
| --- | --- |
| ErrorsBurnFast, ErrorsBurnSlow, LatencyBurnFast, LatencyBurnSlow | [slo-burn.md](slo-burn.md) |
| ServiceDown, ReplicasMissing, TargetDown | [service-down.md](service-down.md) |
| DatabaseDown | [database-down.md](database-down.md) |
| RolloutStuck, MigrationFailed | [bad-release.md](bad-release.md) |
| NodeDown | [node-down.md](node-down.md) |
| BackupMissing, or data lost | [restore.md](restore.md) |
