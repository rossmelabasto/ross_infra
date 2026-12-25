#!/usr/bin/env python3
"""Turn a Cloudflare "list DNS records" response (stdin) into a tfvars.json file (stdout).

Usage: records-to-tfvars.py ZONE_ID ZONE_NAME < response.json > private.auto.tfvars.json
"""

import json
import re
import sys
from collections import Counter


def base_key(record: dict, zone: str) -> str:
    label = record["name"].removesuffix(zone).rstrip(".") or "apex"
    return re.sub(r"[^a-z0-9_]", "_", f"{record['type']}_{label}".lower())


def convert(records: list[dict], zone_id: str, zone: str) -> dict:
    repeated = Counter(base_key(r, zone) for r in records)
    output, exposed = {}, []
    for record in sorted(records, key=lambda r: (r["type"], r["name"], r["id"])):
        key = base_key(record, zone)
        if repeated[key] > 1:
            key += f"_{record['id'][:6]}"
        if "content" not in record or record.get("data"):
            raise SystemExit(f"{key}: records with structured data are not supported yet")
        fields = ("id", "type", "name", "content", "proxied", "ttl", "priority", "comment")
        output[key] = {f: record[f] for f in fields if record.get(f) is not None}
        if record["type"] in ("A", "AAAA") and not record.get("proxied"):
            exposed.append(key)
    return {
        "zone_id": zone_id,
        "zone_name": zone,
        "records": output,
        "dns_only_addresses": exposed,
    }


def main() -> None:
    if len(sys.argv) != 3:
        raise SystemExit(__doc__)
    response = json.load(sys.stdin)
    pages = (response.get("result_info") or {}).get("total_pages", 1)
    if not response.get("success") or pages > 1:
        raise SystemExit("The response is an error or has more pages: raise per_page.")
    json.dump(convert(response["result"], *sys.argv[1:]), sys.stdout, indent=2)
    print()


if __name__ == "__main__":
    main()
