# Game days

`make gamedays` breaks the cluster on purpose, with constant traffic, and measures two things: what users notice, and how long it takes until an alert fires and until everything is well again.

## Conditions

- One laptop: Intel Core Ultra 7 255HX, 16 GB of memory, Arch Linux, December 25, 2026. The two nodes are containers on it.
- The real application, ross_shopping_list at `489f74e`: two replicas, one on each node.
- 20 requests per second for the whole run, each on a new TLS connection, with a limit of 5 seconds. Four out of five read a list. The fifth adds an item, and at the end the database must have every item that got a success.
- 30 seconds of healthy traffic before each failure.
- A request is **failed** if the answer is not 2xx or 3xx, or does not arrive. It is **slow** if it succeeded in more than 500 ms.
- **Recovered** is the moment from which all replicas and the database are ready and requests go well, and stay so for 10 seconds (60 when a node dies).
- When an incident needs a person, the script does what the runbook says as soon as the alert fires. A real person takes longer to read it, so those recovery times are a minimum.
- All results come from the same version of the scripts and one cluster: 42 runs in under an hour.

**Alerts fire here sooner than they would in a service with history.** Prometheus starts empty before every run, so that the errors of one do not count in the next. The one-hour window then holds only seconds of healthy traffic and any outage fills it. With hours of history a total outage pages in the fifth minute, which is what `make check` proves with synthetic traffic. Read the times of the burn-rate alerts as "it fires for this failure", not as how fast it would be. The alerts for causes, such as NodeDown, do not depend on history.

## Results

Median, with the lowest and highest in parentheses when they differ. Times are seconds since the failure was caused.

| Failure | Runs | Failed requests | Until users stop noticing | First expected alert | Recovered |
| --- | --- | --- | --- | --- | --- |
| A release, with its migration job | 5 | **0** of 2,931 | never noticed | none needed | 19.1 (17.9 to 20.2) |
| The agent node drained | 5 | **0** of 1,896 | never noticed | none needed | 9.2 (8.2 to 9.2) |
| One of the two replicas killed | 5 | **0** of 1,738 | never noticed | none needed | 7.0 (7.0 to 7.5) |
| Both replicas killed | 3 | 21 (21 to 59) | 3.1 (3.1 to 4.1) | in one run, at 9.6 | 6.9 (6.9 to 7.7) |
| A release that cannot start | 3 | **0** of 6,386 | never noticed | RolloutStuck, 53.9 (50.7 to 56.6) | 96.2 (96.0 to 96.4), alone |
| A release that refuses its public address | 3 | 238 (237 to 286) | 29.6 (29.5 to 32.7) | **none** | 30.8 (30.7 to 33.9), alone |
| A migration that breaks the running version | 3 | 232 (132 to 271) | 11.6 (6.6 to 13.6) | ErrorsBurnFast, 11.2 (6.4 to 13.4) | 12.7 (7.7 to 14.7), repaired |
| PostgreSQL killed | 3 | 101 (100 to 101) | 5.1 (5.0 to 5.1) | ErrorsBurnFast, 8.0 (5.9 to 10.1) | 6.2, alone |
| PostgreSQL stopped | 3 | 369 (368 to 393) | 18.5 (18.4 to 19.7) | ErrorsBurnFast, 10.7 (9.6 to 11.7) | 25.1 (24.2 to 27.1), repaired |
| A query 600 ms slower | 3 | 158 (134 to 320), and 179 slow | 17.5 (16.3 to 22.4) | LatencyBurnFast, 15.4 (14.4 to 20.2) | 18.7 (17.5 to 27.6), repaired |
| The agent node dies | 3 | 40 (37 to 46), and 210 slow | 50.7 (48.7 to 54.0) | NodeDown, 67.7 (64.5 to 73.0) | 83.9 (82.5 to 86.7), alone |
| The server node restarts | 3 | 520 (510 to 565) | 26.8 (25.8 to 29.3) | **none expected** | 28.0 (27.0 to 33.4), alone |

**No scenario lost a write that the application had confirmed**, out of 33,914 requests, one in five of them a write.

## What they showed

**Zero lost requests is true for these cases and at this traffic.** Releases, drains and the death of one replica lost nothing in 15 runs. That is 6,565 requests at 20 per second, not a load test.

**For a killed replica, that zero was partly luck.** The first run on GitHub Actions lost 1 request of 325, and one of three later runs here lost 6 of 353, all within 0.7 seconds. Repeating it with about 130 reads per second and six kills in a row, against the stand-in application, showed two ways to lose one:

| How the replica dies | Failed requests | What the user gets |
| --- | --- | --- |
| Its pod is deleted by force, as in the table above | 26 of 1,883 | 503 from the replica itself, or 502 |
| The same, without the network policies | 0 of 2,312 | |
| Its process is killed | 1 to 3 per kill, in four kills | 502 from the ingress |

Deleting by force removes the pod from the API while its process is still alive for a moment. Without a pod, the network policies stop letting it reach PostgreSQL, so it answers 503 to what still reaches it. The policies stay: they matter more than those requests, and a planned stop drains first. A client that cannot lose a request has to retry it.

**An alert on 5xx does not see everything.** A release with a wrong `ALLOWED_HOSTS` answers 400 to everyone, its probes pass, and no alert fires. What catches it is the check at the end of the deploy, which asks through the public name. It still costs about 22 seconds of errors, because the check runs when the release is already out. Avoiding that needs a canary.

**Expand and contract is not a formality.** Renaming a column breaks the version that is running, at once and in every replica. Probes stay green because they do not read that table.

**A slow query becomes an outage.** At 20 requests per second, 600 ms more in one query fills the 16 threads of the two replicas. Requests wait until they time out. Probes wait in the same queue, so in one run the replicas also left the service and users got 503.

**The server node is the single point of failure it looks like**, and losing it also takes the monitoring down, so nothing can alert in time. That needs a check from outside the cluster.

## What they changed

| Found | Change | Before and after |
| --- | --- | --- |
| Killing the agent took the whole shop down. CoreDNS has one copy and it was there: the replica that survived could not find PostgreSQL, its threads filled with lookups that took 5 seconds, and its liveness probe restarted it | CoreDNS runs on the server node, which was already a single point of failure | From both replicas not ready, for as long as the node was down, to the row in the table |
| With the agent dead, about 1 request in 8 failed: three attempts, one second each, and all of them landed on the dead replica | Five attempts of 300 ms | From 123 and 129 failed requests to 40 (37 to 46), and from 401 and 428 slow ones to 210 (167 to 229) |
| One of the runs with the agent dead showed no effect at all. The script counted a pod that was leaving and started with both replicas on the server | The script checks that each node has one, and every scenario was run again | |

The "before" numbers come from two runs with the same script and the old configuration.

## Repeat them

```bash
IMAGE=ross-shopping-list:1 make up
python3 gamedays/run.py --repeat 3 node-down slow-database
```

Every run is saved in `.local/gamedays-*.jsonl`. The numbers change with the machine. The zeros should not.

