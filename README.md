# ross_infra

Infrastructure as code for a homelab, in two parts:

- **[`cloudflare/`](cloudflare)**: the DNS of a live domain, described in OpenTofu and ready to be imported without changing a record.
- **[`kubernetes/`](kubernetes) and [`observability/`](observability)**: a small cluster that runs a Django application with PostgreSQL, with metrics, logs, traces and alerts. It is broken on purpose, and what users and alerts notice is measured.

Everything runs on a laptop and costs nothing.

![The dashboard while a node is down: some requests fail, latency rises and four alerts fire](docs/images/node-down.webp)

*The agent node dies at about 06:33. This run was made for the picture and is not in the results below.*

## Try it

You need Linux, Docker, Python 3.12 or newer, `jq` and about 3 GB of free memory.

```bash
make tools      # pinned binaries in ~/.local/bin, with their checksums verified
make check      # every check that needs no cluster
make up         # the cluster with everything in it
make test       # TLS, policies, a real restore, and telemetry end to end
make grafana    # http://127.0.0.1:13300
make gamedays   # break it and measure
make down       # delete it all
```

`make up` uses a small stand-in application. To run [ross_shopping_list](https://github.com/rossmelabasto/ross_shopping_list) instead, build its image and pass its name:

```bash
IMAGE=ross-shopping-list:1 make up
```

## How it works

```mermaid
flowchart LR
  user([Browser]) -->|HTTPS| traefik[Traefik]
  traefik --> shop[Django, two replicas]
  shop --> db[(PostgreSQL)]
  job[Migration job] -->|before each release| db
  db -->|daily dump, tested restore| backups[(Backups)]
  traefik & shop -.logs, traces.-> otel[OpenTelemetry Collector]
  otel --> loki[Loki] & tempo[Tempo]
  prom[Prometheus] -.metrics.-> traefik & shop
  loki & tempo & prom --> grafana[Grafana]
```

- **A release does not interrupt anyone.** Migrations run first, new replicas must be ready before old ones leave, and a release that does not answer to users is rolled back.
- **Traffic is denied unless a policy allows it**, and pods run under the restricted security profile. The tests try to break both rules.
- **A backup counts only once it has been restored.** `make test` drops the database, restores it and compares the contents.
- **Alerts follow the error budget**: 99.5% of requests without a server error and 99% under 500 ms, with two windows and two burn rates.
- **The first import cannot change DNS.** A guard rejects any plan that is not only imports, and CI can only plan.

[Architecture](docs/architecture.md) has the decisions and what was left out. [Cloudflare](docs/cloudflare.md) has the import and where the state goes. There is a [runbook](docs/runbooks) for every alert.

## Game days

`make gamedays` causes twelve kinds of failure under constant traffic: 20 requests per second to the real application, for 42 runs. Some of the results, as medians:

| Failure | Failed requests | Recovered in |
| --- | --- | --- |
| A release with its migration, five times | 0 of 2,931 | 19 s, unnoticed |
| One of two replicas killed, five times | 0 of 1,738, [but not always](docs/game-days.md#what-they-showed) | 7 s |
| A release that cannot start | 0 | 96 s, rolled back alone |
| A migration that breaks the running version | 232 | 13 s, undone when the alert fired |
| PostgreSQL killed | 101 | 6 s, alone |
| The agent node dies | 40 | 84 s, alone |
| The only server node restarts | 520 | 28 s, alone |

No confirmed write was lost in any run. They also found real mistakes: DNS had a single copy on the node that was supposed to be expendable, and the ingress gave up too late on a dead replica. Fixing the second cut failed requests from about 126 to 40.

Alerts fire sooner here than in a service with history. [Game days](docs/game-days.md) explains why, with the conditions, every result, and what the alerts did not see.

## Tests

`make check` runs without a cluster: format, lint and security rules, chart tests, alert rules against six hours of synthetic traffic, OpenTofu tests with a mocked provider, and a rehearsal of the import with the real provider against a fake read-only API.

`make test` needs the cluster. It takes less than a minute.

GitHub Actions is set up to run both, plus a release that must not lose a request and a crash that may lose at most one second of them.

## Known limits

- It is a laptop, not production: one physical machine, two nodes that are containers, and clusters that live for hours.
- The server node is a single point of failure for the control plane, the ingress and the database.
- The Cloudflare code has not run against the real API yet. The import was rehearsed with a copy of the real records.
- ross_shopping_list has no OpenTelemetry yet, so its traces end at the ingress. Those of the stand-in go all the way.
- Alerts are visible in Prometheus and Grafana, and nobody is called.

Built by [Rossmel Abasto](https://portfolio.rossmel.com) with Claude Code. MIT license.
