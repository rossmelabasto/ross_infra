#!/usr/bin/env python3
"""Break the cluster on purpose and measure what users and alerts notice.

Usage: run.py [--repeat N] [scenario ...]     (default: every scenario, 3 times)
"""

import argparse
import json
import os
import statistics
import subprocess
import time
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path

from applications import ShoppingList, StandIn
from load import Client, Load

ROOT = Path(__file__).resolve().parent.parent
LOCAL = ROOT / ".local"
ENV = os.environ | {"KUBECONFIG": str(LOCAL / "kubeconfig")}
CLUSTER = "k3d-ross-infra"
PER_SECOND = 20
WARM_UP = 30
SETTLE = 10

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


def healthy() -> bool:
    web = json.loads(shop("get", "deployment", "shop", "-o", "json"))
    database = json.loads(shop("get", "statefulset", "postgres", "-o", "json"))
    nodes = json.loads(kubectl("get", "nodes", "-o", "json"))["items"]
    status = web["status"]
    return (
        status.get("observedGeneration") == web["metadata"]["generation"]
        and status.get("replicas") == status.get("availableReplicas") == web["spec"]["replicas"]
        and status.get("updatedReplicas") == web["spec"]["replicas"]
        and database["status"].get("readyReplicas") == 1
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


def web_pods() -> list[str]:
    return shop("get", "pods", "-l", "app.kubernetes.io/component=web", "-o", "name").split()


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
    "bad-release-errors": Scenario(
        "A release that passes every check and fails some requests",
        lambda: deploy("--set-string", application().faulty, SKIP_SMOKE="1"),
        expect={"ErrorsBurnFast"},
        repair=lambda: sh("helm", "rollback", "shop", "--namespace", "shop", "--wait"),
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
        "The database takes 600 ms more on each request",
        lambda: psql(application().slow),
        expect={"LatencyBurnFast"},
        repair=lambda: psql(application().fast),
    ),
    "node-down": Scenario(
        "The agent node dies and stays down",
        lambda: sh("docker", "kill", f"{CLUSTER}-agent-0"),
        expect={"NodeDown"},
        cleanup=lambda: sh("docker", "start", f"{CLUSTER}-agent-0"),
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


def run(scenario: Scenario) -> dict:
    wait_until(healthy, 300, "a healthy cluster before starting")
    fresh_prometheus()
    load = Load(application(), PER_SECOND)
    alerts: dict[str, float] = {}

    def watch() -> bool:
        for name in firing():
            alerts.setdefault(name, time.time())
        return bool(scenario.expect & alerts.keys())

    try:
        with load:
            time.sleep(WARM_UP)
            if (early := firing()) or any(s.failed for s in load.samples):
                raise RuntimeError(f"not healthy before starting: {early or load.samples[-1]}")
            injector_started = time.time()
            scenario.inject()
            injected = time.time()
            if scenario.expect and scenario.repair:
                wait_until(watch, 600, f"any of {scenario.expect}")
                scenario.repair()
            # Without a repair the cluster heals alone: keep watching for the alert until it does.
            restored = None
            limit = time.time() + 400
            while restored is None or time.time() < restored + SETTLE:
                if time.time() > limit:
                    raise TimeoutError("the service did not recover")
                try:
                    watch()
                    failing = any(s.failed for s in load.samples[-PER_SECOND:])
                    if restored is None and not failing and service_restored():
                        restored = time.time()
                except (RuntimeError, ValueError):
                    pass
                time.sleep(0.5)
    finally:
        if scenario.cleanup:
            scenario.cleanup()

    # Injecting a release takes as long as the release, so its clock starts with the command.
    zero = injector_started
    during = [s for s in load.samples if s.at >= zero]
    failed = [s for s in during if s.failed]
    detected = [at for name, at in alerts.items() if name in scenario.expect]
    return {
        "requests": len(during),
        "failed": len(failed),
        "lost_writes": application().lost_writes(load.samples),
        "outcomes": dict(Counter(s.outcome for s in failed)),
        "failing_seconds": round(
            max(s.at + s.seconds for s in failed) - min(s.at for s in failed), 1
        )
        if failed
        else 0,
        "slow": sum(s.seconds > 0.5 for s in during if not s.failed),
        "slowest_seconds": round(max(s.seconds for s in during), 2),
        "inject_seconds": round(injected - zero, 1),
        "detected_seconds": round(min(detected) - zero, 1) if detected else None,
        "last_failure_seconds": round(max(s.at for s in failed) - zero, 1) if failed else None,
        "restored_seconds": round(restored - zero, 1),
        "alerts": {
            name: round(at - zero, 1) for name, at in sorted(alerts.items(), key=lambda a: a[1])
        },
    }


def service_restored() -> bool:
    web = json.loads(shop("get", "deployment", "shop", "-o", "json"))
    status = web["status"]
    wanted = web["spec"]["replicas"]
    return (
        status.get("observedGeneration") == web["metadata"]["generation"]
        and status.get("availableReplicas", 0) >= wanted
        and status.get("updatedReplicas", 0) >= wanted
        and status.get("unavailableReplicas", 0) == 0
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
        for key in ("failed", "detected_seconds", "restored_seconds"):
            values = [r[key] for r in results if r[key] is not None]
            if values:
                print(
                    f"  {key}: median {statistics.median(values)}, from {min(values)} to {max(values)}"
                )
    print(f"saved in {output.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
