# A node is not ready

**The agent.** Kubernetes takes about 40 seconds to declare it lost. Until then the ingress retries on the other replica, so users should only notice some slower requests. The missing replica is created on the other node 30 seconds after that.

**The server.** Everything is down: it is the only one with the control plane, the ingress and the database. This is the main limit of this cluster.

1. `docker ps --all --filter name=k3d-ross-infra` shows which one stopped.
2. `docker start k3d-ross-infra-agent-0` (or `-server-0`).
3. `kubectl get nodes --watch` until it is `Ready`.
4. Replicas do not move back to the agent by themselves. To spread them again: `kubectl --namespace shop rollout restart deployment/shop`
