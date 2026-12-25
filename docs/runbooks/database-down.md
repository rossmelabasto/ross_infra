# PostgreSQL is not ready

Every replica of the shop leaves the service, so users get 503. The shop recovers by itself when the database does. Do not restart it.

1. `kubectl --namespace shop get statefulset,pod -l app.kubernetes.io/name=postgres`
2. By state:
   - **No pod, zero replicas**: someone scaled it down. `kubectl --namespace shop scale statefulset/postgres --replicas=1`
   - **Running, not ready**: read `kubectl --namespace shop logs postgres-0`. After a crash it replays its log, and that can take a while. Wait.
   - **CrashLoopBackOff, "No space left on device"**: the volume is full. Old backups are on another volume, so deleting them does not help. The `local-path` class cannot grow a volume: restore into a larger one.
   - **Pending**: its volume lives on the server node. It cannot start anywhere else.
3. If the data is damaged, follow [restore.md](restore.md).
