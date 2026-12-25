import importlib.util
import json
import unittest
from collections import Counter
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parent.parent
FIXTURE = SCRIPTS.parent / "cloudflare/tests/fixtures/zone.json"


def load(name: str):
    spec = importlib.util.spec_from_file_location(name.replace("-", "_"), SCRIPTS / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


guard = load("plan-guard")
converter = load("records-to-tfvars")


def change(*actions: str, importing: bool = False) -> dict:
    body = {"actions": list(actions)}
    if importing:
        body["importing"] = {"id": "zone/record"}
    return {"change": body}


class PlanGuard(unittest.TestCase):
    def verdict(self, *changes: dict, import_only: bool = False):
        return guard.verdict(guard.summarise({"resource_changes": list(changes)}), import_only)

    def test_a_clean_import_passes(self):
        self.assertIsNone(self.verdict(change("no-op", importing=True), import_only=True))

    def test_an_import_that_also_updates_does_not(self):
        self.assertIsNotNone(self.verdict(change("update", importing=True), import_only=True))

    def test_a_reviewed_change_passes_without_import_only(self):
        self.assertIsNone(self.verdict(change("create"), change("update")))

    def test_deleting_and_replacing_always_fail(self):
        self.assertIsNotNone(self.verdict(change("delete")))
        self.assertIsNotNone(self.verdict(change("delete", "create")))
        self.assertIsNotNone(self.verdict(change("create", "delete")))

    def test_the_summary_counts_each_kind_once(self):
        counts = guard.summarise(
            {
                "resource_changes": [
                    change("no-op", importing=True),
                    change("delete", "create"),
                    change("read"),
                ]
            }
        )
        self.assertEqual(counts, Counter({"import": 1, "replace": 1}))


class RecordsToTfvars(unittest.TestCase):
    def convert(self, records):
        return converter.convert(records, "0" * 32, "example.com")

    def test_the_fixture_keeps_every_record(self):
        records = json.loads(FIXTURE.read_text())["result"]
        result = self.convert(records)
        self.assertEqual({r["id"] for r in result["records"].values()}, {r["id"] for r in records})
        self.assertEqual(result["dns_only_addresses"], ["a_api"])

    def test_keys_do_not_depend_on_the_order_of_the_response(self):
        records = json.loads(FIXTURE.read_text())["result"]
        self.assertEqual(self.convert(records), self.convert(records[::-1]))

    def test_structured_records_stop_the_conversion(self):
        record = {
            "id": "1" * 32,
            "type": "SRV",
            "name": "a.example.com",
            "content": "x",
            "data": {"port": 1},
        }
        with self.assertRaises(SystemExit):
            self.convert([record])


if __name__ == "__main__":
    unittest.main()
