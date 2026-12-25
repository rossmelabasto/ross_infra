#!/usr/bin/env python3
"""A read-only stand-in for the two Cloudflare endpoints this module uses.

It serves a saved zone and refuses every write, so a plan or an import that tried to
change something would fail instead of passing unnoticed.

Usage: fake_api.py ZONE_JSON PORT REQUEST_LOG
"""

import json
import re
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

SETTINGS = {"min_tls_version": "1.2"}


def build_handler(records: dict, log_path: str):
    class Handler(BaseHTTPRequestHandler):
        def reply(self, status: int, result) -> None:
            ok = status == 200
            errors = [] if ok else [{"code": status, "message": "refused by the fake API"}]
            body = json.dumps(
                {"success": ok, "errors": errors, "messages": [], "result": result}
            ).encode()
            self.send_response(status)
            self.send_header("content-type", "application/json")
            self.send_header("content-length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def handle_any(self) -> None:
            with open(log_path, "a") as log:
                log.write(f"{self.command} {self.path}\n")
            if self.command != "GET":
                return self.reply(405, None)
            path = self.path.split("?")[0]
            match = re.search(r"/zones/[^/]+/(dns_records|settings)/([^/]+)$", path)
            if match and match[1] == "dns_records" and match[2] in records:
                return self.reply(200, records[match[2]])
            if match and match[1] == "settings" and match[2] in SETTINGS:
                value = SETTINGS[match[2]]
                return self.reply(200, {"id": match[2], "value": value, "editable": True})
            return self.reply(404, None)

        do_GET = do_POST = do_PUT = do_PATCH = do_DELETE = handle_any

        def log_message(self, *args) -> None:
            pass

    return Handler


def main() -> None:
    zone_file, port, log_path = sys.argv[1:]
    with open(zone_file) as file:
        records = {r["id"]: r for r in json.load(file)["result"]}
    ThreadingHTTPServer(("127.0.0.1", int(port)), build_handler(records, log_path)).serve_forever()


if __name__ == "__main__":
    main()
