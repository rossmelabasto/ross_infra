#!/usr/bin/env python3
"""Summarise a JSON plan (stdin) without names or values, and stop the dangerous ones.

Usage: tofu show -json plan.tfplan | plan-guard.py [--import-only]

Deleting or replacing always fails. With --import-only, any change at all fails.
"""

import json
import sys
from collections import Counter


def summarise(plan: dict) -> Counter:
    counts: Counter = Counter()
    for resource in plan.get("resource_changes", []):
        change = resource["change"]
        actions = change["actions"]
        if change.get("importing"):
            counts["import"] += 1
        if "delete" in actions:
            counts["replace" if "create" in actions else "delete"] += 1
        elif actions not in (["no-op"], ["read"]):
            counts[actions[0]] += 1
    return counts


def verdict(counts: Counter, import_only: bool) -> str | None:
    if counts["delete"] or counts["replace"]:
        return "The plan deletes or replaces something that is live."
    if import_only and (counts["create"] or counts["update"]):
        return "The first import must not change anything: fix the variables, not the zone."
    return None


def main() -> None:
    plan = json.load(sys.stdin)
    if plan.get("errored") or "resource_changes" not in plan:
        raise SystemExit("This is not a complete plan.")
    counts = summarise(plan)
    print(" ".join(f"{k}={counts[k]}" for k in ("import", "create", "update", "replace", "delete")))
    problem = verdict(counts, "--import-only" in sys.argv[1:])
    if problem:
        raise SystemExit(problem)


if __name__ == "__main__":
    main()
