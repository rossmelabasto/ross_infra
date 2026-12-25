"""What the chart promises, read from its rendered output."""

import json
import subprocess
import unittest
from pathlib import Path

CHART = Path(__file__).resolve().parent.parent / "charts/shop"


def render(*arguments: str) -> list[dict]:
    text = subprocess.run(
        ["helm", "template", "shop", str(CHART), "--namespace", "shop", *arguments],
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    # kubectl turns YAML into JSON without needing a cluster or a YAML library.
    documents = [d for d in text.split("\n---\n") if "kind:" in d]
    return [
        json.loads(
            subprocess.run(
                [
                    "kubectl",
                    "patch",
                    "--local",
                    "-f",
                    "-",
                    "--type=merge",
                    "-p",
                    "{}",
                    "-o",
                    "json",
                ],
                input=document,
                capture_output=True,
                text=True,
                check=True,
            ).stdout
        )
        for document in documents
        if "traefik.io" not in document.split("kind:")[0]
    ]


def find(documents: list[dict], kind: str) -> dict:
    return next(d for d in documents if d["kind"] == kind)


class Chart(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.documents = render("--set", "cleanup.enabled=true", "--set", "env.LOG_LEVEL=INFO")
        cls.web = find(cls.documents, "Deployment")
        cls.job = find(cls.documents, "Job")
        cls.cron = find(cls.documents, "CronJob")
        cls.pods = [
            cls.web["spec"]["template"]["spec"],
            cls.job["spec"]["template"]["spec"],
            cls.cron["spec"]["jobTemplate"]["spec"]["template"]["spec"],
        ]

    def test_migrations_run_before_the_release(self):
        hooks = self.job["metadata"]["annotations"]["helm.sh/hook"].split(",")
        self.assertEqual(set(hooks), {"pre-install", "pre-upgrade"})

    def test_every_pod_uses_the_same_image_and_settings(self):
        containers = [pod["containers"][0] for pod in self.pods]
        self.assertEqual(len({c["image"] for c in containers}), 1)
        for container in containers:
            self.assertIn({"name": "LOG_LEVEL", "value": "INFO"}, container["env"])

    def test_every_pod_is_restricted_and_limited(self):
        for pod in self.pods:
            container = pod["containers"][0]
            self.assertTrue(pod["securityContext"]["runAsNonRoot"])
            self.assertFalse(pod["automountServiceAccountToken"])
            self.assertTrue(container["securityContext"]["readOnlyRootFilesystem"])
            self.assertIn("memory", container["resources"]["limits"])

    def test_a_release_never_removes_a_replica_first(self):
        self.assertEqual(self.web["spec"]["strategy"]["rollingUpdate"]["maxUnavailable"], 0)

    def test_there_is_time_to_drain_before_the_kill(self):
        pod = self.web["spec"]["template"]["spec"]
        drain = pod["containers"][0]["lifecycle"]["preStop"]["sleep"]["seconds"]
        # The server gives requests in progress up to 25 seconds after SIGTERM.
        self.assertGreater(pod["terminationGracePeriodSeconds"], drain + 25)

    def test_liveness_does_not_look_at_the_database(self):
        container = self.web["spec"]["template"]["spec"]["containers"][0]
        self.assertEqual(container["livenessProbe"]["httpGet"]["path"], "/healthz")
        self.assertEqual(container["readinessProbe"]["httpGet"]["path"], "/readyz")

    def test_risky_values_are_rejected(self):
        for value in ("replicas=1", "image.tag=latest", "unknown=1"):
            with self.subTest(value), self.assertRaises(subprocess.CalledProcessError):
                render("--set", value)


if __name__ == "__main__":
    unittest.main()
