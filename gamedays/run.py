#!/usr/bin/env python3
"""Break the cluster on purpose and measure what users and alerts notice.

Usage: run.py [--repeat N] [scenario ...]     (default: every scenario, 3 times)
"""

import argparse
import contextlib
import json
import os
import statistics
import subprocess
import threading
import time
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path

from applications import ShoppingList, StandIn
from load import Client, Load, Sample

ROOT = Path(__file__).resolve().parent.parent
LOCAL = ROOT / ".local"
ENV = os.environ | {"KUBECONFIG": str(LOCAL / "kubeconfig")}
CLUSTER = "k3d-ross-infra"
PER_SECOND = 20
WARM_UP = 30
SETTLE = 10
SLOW_SECONDS = 0.5  # the latency objective
WEB = "app.kubernetes.io/component=web"

_application: StandIn | ShoppingList | None = None


def sh(*command: str, check: bool = True, **env: str) -> str:
    done = subprocess.run(command, env=ENV | env, capture_output=True, text=True)
    if check and done.returncode:
        raise RuntimeError(f"{' '.join(command)}\n{done.stdout}{done.stderr}")
    return done.stdout


def kubectl(*arguments: str, check: bool = True) -> str:
    return sh("kubectl", "--request-timeout=10s", *arguments, check=check)


def shop(*arguments: str, check: bool = True) -> str:
    return kubectl("--namespace", "shop", *arguments, check=check)


def deployed_image() -> str:
    return shop("get", "deployment", "shop", "-o", "jsonpath={..image}")


def deploy(*arguments: str, timeout: str = "4m", check: bool = True, **env: str) -> None:
    env |= {"IMAGE": deployed_image(), "DEPLOY_TIMEOUT": timeout}
    sh(str(ROOT / "scripts/deploy.sh"), *arguments, check=check, **env)


def psql(statement: str) -> str:
    return shop("exec", "postgres-0", "--", "psql", "-U", "postgres", "-d", "shop", "-c", statement)


def wait_until(condition: Callable[[], bool], limit: float, what: str) -> float:
    started = time.time()
    while time.time() - started < limit:
        try:
            if condition():
                return time.time()
        except (RuntimeError, ValueError):
            pass  # the API server may be what is down
        time.sleep(0.5)
    raise TimeoutError(what)


def wait_until_steady(condition: Callable[[], bool], hold: float, limit: float) -> float:
    """When the condition began to be true for good: failures take a moment to show."""
    started, since = time.time(), None
    while time.time() - started < limit:
        try:
            since = (since or time.time()) if condition() else None
        except (RuntimeError, ValueError):
            since = None
        if since and time.time() - since >= hold:
            return since
        time.sleep(0.5)
    raise TimeoutError("the service to recover")


def healthy() -> bool:
    web = json.loads(shop("get", "deployment", "shop", "-o", "json"))
    nodes = json.loads(kubectl("get", "nodes", "-o", "json"))["items"]
    return (
        service_restored()
        and web["status"].get("replicas") == web["spec"]["replicas"]
        and all(
            c["status"] == "True"
            for n in nodes
            for c in n["status"]["conditions"]
            if c["type"] == "Ready"
        )
    )


def firing() -> set[str]:
    path = "/api/v1/namespaces/observability/services/prometheus:9090/proxy/api/v1/alerts"
    alerts = json.loads(kubectl("get", "--raw", path))["data"]["alerts"]
    return {a["labels"]["alertname"] for a in alerts if a["state"] == "firing"}


@dataclass
class Scenario:
    summary: str
    inject: Callable[[], object]
    expect: set[str] = field(default_factory=set)  # any of these counts as detected
    repair: Callable[[], object] | None = None  # what the runbook says, done when the alert fires
    cleanup: Callable[[], object] | None = None
    settle: float = SETTLE  # how long everything must stay well to call it recovered


def web_pods() -> list[str]:
    return shop("get", "pods", "-l", WEB, "-o", "name").split()


def fresh_release() -> None:
    deploy("--set-string", f"env.RELEASED_AT={time.time():.0f}")


def drain_agent() -> None:
    kubectl("cordon", f"{CLUSTER}-agent-0")
    sh(
        "kubectl",
        "drain",
        f"{CLUSTER}-agent-0",
        "--ignore-daemonsets",
        "--delete-emptydir-data",
        "--timeout=120s",
    )


def rename_column(old: str, new: str) -> None:
    psql(f"ALTER TABLE {application().table} RENAME COLUMN {old} TO {new}")


def application() -> StandIn | ShoppingList:
    """The game days work with both images: the one that is deployed decides the traffic."""
    global _application
    if _application is None:
        client = Client("shop.localhost", 18443, str(LOCAL / "tls/ca.crt"))
        _application = (StandIn if "stand-in" in deployed_image() else ShoppingList)(client, ENV)
    return _application


SCENARIOS = {
    "release": Scenario("A healthy release, migrations included", fresh_release),
    "drain": Scenario(
        "Drain the agent node for maintenance",
        drain_agent,
        cleanup=lambda: kubectl("uncordon", f"{CLUSTER}-agent-0"),
    ),
    "pod-crash": Scenario(
        "One of two replicas killed without warning",
        lambda: shop("delete", "--force", "--grace-period=0", web_pods()[0]),
    ),
    "all-pods-crash": Scenario(
        "Every replica killed at once",
        lambda: shop("delete", "--force", "--grace-period=0", *web_pods()),
        expect={"ServiceDown", "ErrorsBurnFast"},
    ),
    "bad-release-crash": Scenario(
        "A release that cannot start",
        lambda: deploy(
            "--set-string", "env.GUNICORN_CMD_ARGS=--config=/missing.py", timeout="2m", check=False
        ),
        expect={"RolloutStuck"},
    ),
    "bad-release-config": Scenario(
        "A release that is ready but refuses its own public address",
        lambda: deploy("--set-string", "env.ALLOWED_HOSTS=wrong.example.com", check=False),
    ),
    "bad-migration": Scenario(
        "A migration renames a column that the running version uses",
        lambda: rename_column(application().column, "renamed"),
        expect={"ErrorsBurnFast"},
        repair=lambda: rename_column("renamed", application().column),
    ),
    "database-crash": Scenario(
        "PostgreSQL killed without warning",
        lambda: shop("delete", "--force", "--grace-period=0", "pod/postgres-0"),
        expect={"DatabaseDown", "ServiceDown", "ErrorsBurnFast"},
    ),
    "database-down": Scenario(
        "PostgreSQL stopped until someone starts it",
        lambda: shop("scale", "statefulset/postgres", "--replicas=0"),
        expect={"DatabaseDown", "ServiceDown", "ErrorsBurnFast"},
        repair=lambda: shop("scale", "statefulset/postgres", "--replicas=1"),
    ),
    "slow-database": Scenario(
        "A query that every request makes takes 600 ms more",
        lambda: psql(application().slow),
        expect={"LatencyBurnFast"},
        repair=lambda: psql(application().fast),
    ),
    "node-down": Scenario(
        "The agent node dies and stays down",
        lambda: sh("docker", "kill", f"{CLUSTER}-agent-0"),
        expect={"NodeDown"},
        cleanup=lambda: sh("docker", "start", f"{CLUSTER}-agent-0"),
        settle=60,  # Kubernetes needs about 40 seconds to notice, and nothing looks wrong before
    ),
    "server-restart": Scenario(
        "The only server node restarts, with the control plane, the ingress and the database",
        lambda: sh("docker", "restart", f"{CLUSTER}-server-0"),
    ),
}


def fresh_prometheus() -> None:
    """Without this, the errors of one run would make the next one detect faster."""
    kubectl("--namespace", "observability", "rollout", "restart", "deployment/prometheus")
    sh(
        "kubectl",
        "--namespace",
        "observability",
        "rollout",
        "status",
        "deployment/prometheus",
        "--timeout=120s",
    )


class Watcher(threading.Thread):
    """Notes when each alert fires, also while a command that takes long is running."""

    def __init__(self):
        super().__init__(daemon=True)
        self.fired: dict[str, float] = {}
        self.stopping = threading.Event()

    def run(self) -> None:
        while not self.stopping.wait(0.5):
            # The API server can be what is down.
            with contextlib.suppress(RuntimeError, ValueError):
                for name in firing():
                    self.fired.setdefault(name, time.time())


def nodes_in_use() -> set[str]:
    pods = json.loads(shop("get", "pods", "-l", WEB, "-o", "json"))["items"]
    return {p["spec"]["nodeName"] for p in pods if "deletionTimestamp" not in p["metadata"]}


def spread_replicas() -> None:
    """After losing a node both replicas end on the other one, and Kubernetes leaves them there."""
    if len(nodes_in_use()) < 2:
        shop("rollout", "restart", "deployment/shop")
        sh("kubectl", "-n", "shop", "rollout", "status", "deployment/shop", "--timeout=120s")
        wait_until(lambda: len(nodes_in_use()) == 2, 60, "one replica on each node")


def run(scenario: Scenario) -> dict:
    wait_until(healthy, 300, "a healthy cluster before starting")
    spread_replicas()
    fresh_prometheus()
    load = Load(application(), PER_SECOND)
    watcher = Watcher()

    def recovered() -> bool:
        latest = load.samples[-PER_SECOND:]
        return not any(bad(sample) for sample in latest) and service_restored()

    try:
        with load:
            time.sleep(WARM_UP)
            if (early := firing()) or any(s.failed for s in load.samples):
                raise RuntimeError(f"not healthy before starting: {early or load.samples[-1]}")
            watcher.start()
            zero = time.time()
            scenario.inject()
            if scenario.repair:
                wait_until(
                    lambda: bool(scenario.expect & watcher.fired.keys()),
                    600,
                    f"any of {scenario.expect}",
                )
                scenario.repair()
            restored = wait_until_steady(recovered, scenario.settle, 400)
    finally:
        watcher.stopping.set()
        if scenario.cleanup:
            scenario.cleanup()
    wait_until(healthy, 300, "a healthy cluster after finishing")

    during = [s for s in load.samples if s.at >= zero]
    failed = [s for s in during if s.failed]
    affected = [s for s in during if bad(s)]
    fired = dict(sorted(watcher.fired.items(), key=lambda item: item[1]))
    detected = [at for name, at in fired.items() if name in scenario.expect]
    return {
        "requests": len(during),
        "failed": len(failed),
        "failed_writes": sum(s.write_id is not None for s in failed),
        "slow": len(affected) - len(failed),
        "slowest_seconds": round(max(s.seconds for s in during), 2),
        "lost_writes": application().lost_writes(load.samples),
        "outcomes": dict(Counter(s.outcome for s in failed)),
        # Every time counts from the moment the failure is caused.
        "users_from": round(min(s.at for s in affected) - zero, 1) if affected else None,
        "users_until": round(max(s.at + s.seconds for s in affected) - zero, 1)
        if affected
        else None,
        "detected": round(min(detected) - zero, 1) if detected else None,
        "restored": round(restored - zero, 1),
        "alerts": {name: round(at - zero, 1) for name, at in fired.items()},
    }


def bad(sample: Sample) -> bool:
    return sample.failed or sample.seconds > SLOW_SECONDS


def service_restored() -> bool:
    web = json.loads(shop("get", "deployment", "shop", "-o", "json"))
    database = json.loads(shop("get", "statefulset", "postgres", "-o", "json"))
    status, wanted = web["status"], web["spec"]["replicas"]
    return (
        status.get("observedGeneration") == web["metadata"]["generation"]
        and status.get("availableReplicas", 0) >= wanted
        and status.get("updatedReplicas", 0) >= wanted
        and status.get("unavailableReplicas", 0) == 0
        and database["status"].get("readyReplicas") == 1
    )


def main() -> None:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("scenarios", nargs="*", metavar="scenario")
    parser.add_argument("--repeat", type=int, default=3)
    options = parser.parse_args()
    if unknown := set(options.scenarios) - SCENARIOS.keys():
        parser.error(f"unknown: {', '.join(unknown)}. There are: {', '.join(SCENARIOS)}")

    output = LOCAL / f"gamedays-{datetime.now(UTC):%Y%m%dT%H%M%SZ}.jsonl"
    for name in options.scenarios or SCENARIOS:
        results = []
        for number in range(1, options.repeat + 1):
            result = run(SCENARIOS[name])
            results.append(result)
            with output.open("a") as file:
                file.write(json.dumps({"scenario": name, "run": number, **result}) + "\n")
            print(name, number, json.dumps(result), flush=True)
        for key in ("failed", "slow", "users_until", "detected", "restored"):
            values = [r[key] for r in results if r[key] is not None]
            if values:
                print(
                    f"  {key}: median {statistics.median(values)}, from {min(values)} to {max(values)}"
                )
    print(f"saved in {output.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
