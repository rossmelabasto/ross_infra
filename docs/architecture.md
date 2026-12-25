# Architecture

Two independent parts: the DNS of a live zone as code ([cloudflare.md](cloudflare.md)), and a small Kubernetes platform that runs a Django application with PostgreSQL on a laptop. This page is about the second.

```mermaid
flowchart LR
  user([Browser]) -->|HTTPS| traefik
  subgraph server[server node]
    traefik[Traefik]
    web1[shop]
    db[(PostgreSQL)]
    obs[Prometheus, Loki, Tempo, Grafana]
    c1[collector]
  end
  subgraph agent[agent node]
    web2[shop]
    c2[collector]
  end
  traefik --> web1 & web2
  web1 & web2 --> db
  traefik & web1 -.traces, logs.-> c1
  web2 -.traces, logs.-> c2
  c1 & c2 -.-> obs
```

The nodes are containers, made by [k3d](https://k3d.io). Kubernetes is k3s 1.37, with its own Traefik and network policy controller.

## Release

`scripts/deploy.sh` runs one `helm upgrade`:

1. A job applies the migrations (`pre-upgrade` hook). If it fails, Helm stops there and the old version keeps serving.
2. New replicas come up one at a time (`maxSurge: 1`, `maxUnavailable: 0`). Each one must answer `/readyz`, which checks the database and the migrations, and stay ready for 5 seconds before an old one leaves.
3. An old replica leaves the service, waits 5 seconds so the ingress stops sending to it, and only then gets `SIGTERM`. It has up to 25 seconds to finish its requests.
4. If the release does not become ready, `--rollback-on-failure` returns to the previous one.
5. The script makes ten requests as a user would: public name, TLS and ingress. Probes ask each pod by its address, so they miss a release that is healthy and refuses its public name. If one request fails, it goes back.

Migrations run while the old version is serving, so every one of them must work with the previous version: add first, remove one release later. That is a rule for the application and nothing here can enforce it.

## Rules that hold

1. **Nothing talks to anything unless a policy says so.** Every namespace starts by denying all traffic, in and out. `make test` starts a pod that tries to reach PostgreSQL without permission and expects it to fail, and one with permission and expects it to work.
2. **Pods run under the restricted profile**: not root, no capabilities, read-only root filesystem, no service account token. The exception is the log collector, which reads files of the node as root. It has a namespace to itself, a single capability, and no token.
3. **No secret is in the repository or on the disk of the laptop**, other than the key of the local certificate, which is in `.local/` and ignored by git.
4. **Liveness never looks at the database.** Restarting the application does not fix a database, and would turn one failure into two.

## Decisions

| Decision | Instead of | Why |
| --- | --- | --- |
| Secrets generated when the cluster is created | SOPS with age, External Secrets | The cluster lives for minutes and nothing outside needs its passwords. Encrypted files in git make sense when a cluster must be recreated with the same secrets, and External Secrets when there is a vault. The chart only knows the name of a Secret, so either can come later |
| One deploy script | Argo CD or Flux | GitOps pays off when a cluster lives long enough to drift from git, or when several people deploy. Here the cluster is created from git each time, and the controller would take memory from what is being tested |
| PostgreSQL in a plain StatefulSet | CloudNativePG | One instance with a daily dump does not need an operator. For replicas, failover or point-in-time recovery it would be the right choice |
| Own Helm chart for the application, plain manifests for the rest | Charts for everything | Only the application needs release history, hooks and rollback |
| Separate Prometheus, Loki, Tempo and Grafana | kube-prometheus-stack | The whole platform has to fit in 2.5 GB |
| CoreDNS moved to the server node | One copy on any node, as k3s leaves it | On the agent, losing that node also took down DNS for the other. Two copies would survive either node, but the server is already a single point of failure |
| Tempo | Jaeger | Jaeger was the first choice, in memory and without configuration. Version 2.23 no longer has the API that the Jaeger data source of Grafana 13.4 calls, so a trace could not be opened from its log line |
| OpenTelemetry Collector as a DaemonSet | An agent for logs and another for traces | One component receives traces and reads container logs, and it can send to other products without touching the application |
| Up to five attempts and a 300 ms connection timeout at the ingress | Defaults | A dead node stays in the service for about 40 seconds. That choice was measured: see the node game day in [game-days.md](game-days.md) |

## Data

PostgreSQL stores its data in a `local-path` volume: a directory of the server node. It survives restarts of the pod and of the node, and dies with the cluster.

A CronJob makes a `pg_dump` every day, checks that it can be read, and keeps seven. `make backup` makes one now and copies it out of the cluster. In the cluster the backups share a disk with the database, so only that copy protects from losing the disk. The most that can be lost is one day.

`scripts/restore.sh` restores next to the live database and swaps them at the end. `make test` drops the database, restores it and compares the contents by hash.

## What is measured

- **Requests**: Traefik counts them by status and duration. The objectives use these numbers and not the application's, because when no replica is left only the ingress sees the errors.
- **Traces**: they start in Traefik and continue in the application if it is instrumented and reads the W3C `traceparent` header. The stand-in does. ross_shopping_list has no OpenTelemetry yet, so its traces end at the ingress.
- **Logs**: containers write JSON on their output. The collector reads the files of the node and sends them to Loki with the namespace, pod and container.
- **State**: kube-state-metrics for replicas, jobs and nodes; the kubelets for memory and CPU.

Objectives over 30 days: 99.5% of requests without a server error, and 99% in under 500 ms. Alerts use two windows and two burn rates, [as in the SRE workbook](https://sre.google/workbook/alerting-on-slos/). `promtool` tests them against six hours of synthetic traffic: a total outage pages in the fifth minute, and a leak of 4% of the requests is caught by the slow alert only.

There is no Alertmanager: an alert that fires is visible in Prometheus and Grafana, and nobody is called.

## Size

With the real application, the two node containers used between 1.6 and 2.2 GiB in total during the last game days, and up to 2.5 GiB in earlier runs. `docker stats` measured it.

## Limits

- One server node holds the control plane, the ingress and the database. It is a single point of failure, on purpose: a second one does not fit on the laptop next to the rest.
- Logs, metrics and traces are lost when their pod restarts.
- The certificate comes from a local authority made for each cluster. There is no renewal.
- Everything runs on one physical machine, so no result here says anything about a network between machines.
