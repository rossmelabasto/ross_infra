# ross_infra

Infrastructure as code for a homelab, in two parts:

- **[`cloudflare/`](cloudflare)**: the DNS of a live domain, imported into OpenTofu without changing a record.
- **[`kubernetes/`](kubernetes) and [`observability/`](observability)**: a small cluster that runs a Django application with PostgreSQL, with metrics, logs, traces and alerts. It is broken on purpose, and what users and alerts notice is measured.

Everything runs on a laptop and costs nothing.

## Try it

You need Linux, Docker, Python 3.12 or newer, `jq` and about 3 GB of free memory.

```bash
make tools      # pinned binaries in ~/.local/bin, with their checksums verified
make check      # every check that needs no cluster
make up         # the cluster with everything in it
make test       # TLS, policies, a real restore, and telemetry end to end
make grafana    # http://127.0.0.1:13300
make down       # delete it all
```

`make up` uses a small stand-in application. To run [ross_shopping_list](https://github.com/rossmelabasto/ross_shopping_list) instead, build its image and pass its name:

```bash
IMAGE=ross-shopping-list:1 make up
```
