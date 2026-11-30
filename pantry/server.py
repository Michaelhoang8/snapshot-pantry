"""Loopback HTTP API and bundled React application; no external DB endpoints."""

import argparse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import mimetypes
from pathlib import Path
import re
import socket
import sqlite3
import threading
import time
from urllib.parse import parse_qs, urlsplit

from . import legacy
from .analysis import records
from .artifacts import archive
from .contract import ROOT, Conflict, Rejected, canonical, decode, exact
from .service import Service


class Server(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, service, port):
        self.slots = threading.BoundedSemaphore(8)
        self.service = service
        self.legacy = legacy.store(service.directory / "legacy")
        super().__init__(("127.0.0.1", port), Handler)

    def process_request(self, request, address):
        if not self.slots.acquire(blocking=False):
            request.close()
            return
        try:
            super().process_request(request, address)
        except BaseException:
            self.slots.release()
            raise

    def process_request_thread(self, request, address):
        try:
            super().process_request_thread(request, address)
        finally:
            self.slots.release()


class Handler(BaseHTTPRequestHandler):
    server_version = "SnapshotPantry/2"
    header_deadline = 3.0
    body_deadline = 3.0

    def setup(self):
        super().setup()
        self.connection.settimeout(2)

    def handle_one_request(self):
        def expire():
            try:
                self.connection.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass

        self.header_timer = threading.Timer(self.header_deadline, expire)
        self.header_timer.daemon = True
        self.header_timer.start()
        try:
            super().handle_one_request()
        except (ConnectionError, TimeoutError):
            self.close_connection = True
        finally:
            self.header_timer.cancel()

    def parse_request(self):
        try:
            return super().parse_request()
        finally:
            self.header_timer.cancel()

    def log_message(self, *_):
        pass

    def reply(self, code, value, mime="application/json; charset=utf-8", filename=None):
        raw = value if isinstance(value, bytes) else canonical(value)
        self.send_response(code)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(len(raw)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header(
            "Content-Security-Policy",
            "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; connect-src 'self'; img-src 'self' data:; font-src 'self'; object-src 'none'; frame-ancestors 'none'; base-uri 'none'",
        )
        if filename:
            self.send_header(
                "Content-Disposition", f'attachment; filename="{filename}"'
            )
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(raw)

    def body(self, limit):
        lengths = self.headers.get_all("Content-Length", [])
        if (
            self.headers.get("Transfer-Encoding")
            or len(lengths) != 1
            or not re.fullmatch(r"[0-9]{1,9}", lengths[0])
            or not 0 < int(lengths[0]) <= limit
        ):
            raise Rejected(
                "Provide one bounded Content-Length and no transfer encoding"
            )
        types = self.headers.get_all("Content-Type", [])
        if len(types) != 1 or types[0].split(";", 1)[0].strip() != "application/json":
            raise Rejected("Use application/json")
        required, chunks = int(lengths[0]), []
        deadline = time.monotonic() + self.body_deadline
        while required:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise TimeoutError("Request body deadline exceeded")
            self.connection.settimeout(min(remaining, 1))
            chunk = self.rfile.read1(min(required, 65536))
            if not chunk:
                raise Rejected("Incomplete request body")
            required -= len(chunk)
            chunks.append(chunk)
        return decode(b"".join(chunks))

    def context(self):
        allowed = {
            f"127.0.0.1:{self.server.server_port}",
            f"localhost:{self.server.server_port}",
        }
        hosts = self.headers.get_all("Host", [])
        if len(hosts) != 1 or hosts[0] not in allowed:
            raise Rejected("Use this service's exact loopback Host")
        origins = self.headers.get_all("Origin", [])
        if (
            len(origins) > 1
            or origins
            and origins[0] not in {"http://" + host for host in allowed}
        ):
            raise PermissionError("Cross-origin requests are rejected")

    def row_page(self, ident, query):
        values = parse_qs(query, keep_blank_values=True, strict_parsing=True)
        if set(values) - {"offset", "limit", "filter", "search"} or any(
            len(value) != 1 for value in values.values()
        ):
            raise Rejected("Invalid row-query fields")
        offset, limit = values.get("offset", ["0"])[0], values.get("limit", ["25"])[0]
        if (
            not re.fullmatch(r"[0-9]{1,5}", offset)
            or not re.fullmatch(r"[0-9]{1,2}", limit)
            or not 0 <= int(offset) <= 20_000
            or not 1 <= int(limit) <= 75
        ):
            raise Rejected("Rows use an offset up to 20,000 and limit of 1–75")
        selected_filter, search = (
            values.get("filter", ["changed"])[0],
            values.get("search", [""])[0],
        )
        if (
            selected_filter not in ("changed", "all")
            or len(search) > 80
            or any(ord(char) < 32 for char in search)
        ):
            raise Rejected("Invalid record filter")
        report, _, files = self.server.service.report(ident)
        if report["kind"] == "capture":
            left, right = (
                records(files["imported.csv"]),
                records(files["after-delete.csv"]),
            )
            labels = ["Imported source", "Captured current"]
        elif report["outcome"] == "restored":
            parent = self.server.service.report(report["capture_id"])[2]
            left, right = (
                records(parent["after-delete.csv"]),
                records(files["restored.csv"]),
            )
            labels = ["Captured current", "Restored target"]
        else:
            return {
                "rows": [],
                "total": 0,
                "labels": ["Captured current", "No accepted restore"],
            }
        before, after = (
            {row["event_id"]: row for row in left},
            {row["event_id"]: row for row in right},
        )
        rows = []
        for key in sorted(before.keys() | after.keys()):
            original, restored = before.get(key), after.get(key)
            changed = original != restored
            if selected_filter == "changed" and not changed:
                continue
            source = (original or restored)["source_record"]
            if search.casefold() not in (key + " " + source["place"]).casefold():
                continue
            rows.append(
                {
                    "id": key,
                    "left": original,
                    "right": restored,
                    "state": "restored-only"
                    if original is None
                    else "missing-right"
                    if restored is None
                    else "changed"
                    if changed
                    else "unchanged",
                }
            )
        start = int(offset)
        return {
            "rows": rows[start : start + int(limit)],
            "total": len(rows),
            "offset": start,
            "limit": int(limit),
            "labels": labels,
        }

    def route(self):
        self.context()
        url = urlsplit(self.path)
        path = url.path
        if self.command in ("GET", "HEAD"):
            if path == "/api/state":
                return self.reply(
                    200,
                    {
                        "jobs": self.server.service.store.listing(),
                        "worker_error": self.server.service.last_worker_error,
                    },
                )
            if path == "/api/source":
                return self.reply(200, self.server.service.catalog.manifest)
            if path == "/api/source/csv":
                return self.reply(
                    200,
                    self.server.service.catalog.raw,
                    "text/csv; charset=utf-8",
                    "usgs-2026-10.csv",
                )
            match = re.fullmatch(
                r"/api/jobs/([a-f0-9]{32})(?:/(receipt|archive|rows))?", path
            )
            if match:
                ident, kind = match.groups()
                if kind == "rows":
                    return self.reply(200, self.row_page(ident, url.query))
                if url.query:
                    raise Rejected("This route accepts no query parameters")
                if kind == "archive":
                    return self.reply(
                        200,
                        archive(self.server.service.report(ident)[2]),
                        "application/zip",
                        f"snapshot-pantry-{ident}.zip",
                    )
                if kind == "receipt":
                    report, manifest, _ = self.server.service.report(ident)
                    return self.reply(
                        200,
                        {
                            "report": report,
                            "manifest": manifest,
                            "ledger": self.server.service.store.get(ident),
                        },
                        filename=f"snapshot-pantry-{ident}.json",
                    )
                return self.reply(200, self.server.service.snapshot(ident))
            if path == "/legacy/":
                return self.reply(
                    200, legacy.asset("index.html"), "text/html; charset=utf-8"
                )
            if path in ("/legacy/app.js", "/legacy/style.css"):
                return self.reply(
                    200,
                    legacy.asset(path.rsplit("/", 1)[1]),
                    "text/javascript; charset=utf-8"
                    if path.endswith(".js")
                    else "text/css; charset=utf-8",
                )
            if path == "/legacy-dark.css":
                return self.reply(
                    200,
                    (ROOT / "web/legacy-dark.css").read_bytes(),
                    "text/css; charset=utf-8",
                )
            if path == "/legacy/api/state":
                return self.reply(200, self.server.legacy.state())
            match = re.fullmatch(
                r"/legacy/api/snapshots/([1-9][0-9]{0,8})(/zip)?", path
            )
            if match:
                if match[2]:
                    snapshot, content = self.server.legacy.archive(int(match[1]))
                    return self.reply(
                        200,
                        content,
                        "application/zip",
                        f"legacy-{snapshot['collection']}-v{snapshot['version']}.zip",
                    )
                return self.reply(200, self.server.legacy.get(int(match[1])))
            if path.startswith("/fonts/") and path.rsplit("/", 1)[1] in (
                "AlbertSans.ttf",
                "SpaceMono-Regular.ttf",
                "SpaceMono-Bold.ttf",
            ):
                return self.reply(
                    200,
                    (ROOT / "web/fonts" / path.rsplit("/", 1)[1]).read_bytes(),
                    "font/ttf",
                )
            if path == "/":
                return self.reply(
                    200,
                    (ROOT / "dist/index.html").read_bytes(),
                    "text/html; charset=utf-8",
                )
            if re.fullmatch(r"/assets/[A-Za-z0-9_.-]{1,150}", path):
                asset = ROOT / "dist" / path.lstrip("/")
                if asset.is_file():
                    return self.reply(
                        200,
                        asset.read_bytes(),
                        mimetypes.guess_type(asset.name)[0]
                        or "application/octet-stream",
                    )
            return self.reply(404, {"error": "Route not found"})
        if self.command != "POST":
            return self.reply(405, {"error": "Method not supported"})
        value = self.body(6_000_000 if path.startswith("/legacy/") else 8192)
        if path == "/api/jobs":
            keys = self.headers.get_all("Idempotency-Key", [])
            if len(keys) != 1:
                raise Rejected("Provide one Idempotency-Key")
            ident, created = self.server.service.submit(keys[0], value)
            return self.reply(
                201 if created else 200, {"id": ident, "created": created}
            )
        match = re.fullmatch(r"/api/jobs/([a-f0-9]{32})/cancel", path)
        if match:
            exact(value, ("revision",))
            self.server.service.cancel(match[1], value["revision"])
            return self.reply(200, self.server.service.snapshot(match[1]))
        if path == "/legacy/api/snapshots":
            return self.reply(201, self.server.legacy.create(value))
        if path == "/legacy/api/verify":
            exact(value, ("id",))
            return self.reply(200, self.server.legacy.verify(value["id"]))
        if path == "/legacy/api/compare":
            exact(value, ("before", "after"))
            return self.reply(
                200, self.server.legacy.compare(value["before"], value["after"])
            )
        return self.reply(404, {"error": "Route not found"})

    def handle_route(self):
        try:
            self.route()
        except (Conflict, legacy.module.Conflict) as error:
            self.reply(409, {"error": str(error)})
        except (KeyError, legacy.module.Missing):
            self.reply(404, {"error": "Record not found"})
        except legacy.module.Integrity as error:
            self.reply(422, {"error": str(error)})
        except PermissionError as error:
            self.reply(403, {"error": str(error)})
        except (ValueError, UnicodeError, RecursionError) as error:
            self.reply(400, {"error": str(error)[:500]})
        except (RuntimeError, TimeoutError, sqlite3.OperationalError, OSError) as error:
            try:
                self.reply(
                    503, {"error": "Local operation unavailable: " + str(error)[:300]}
                )
            except OSError:
                pass

    do_GET = handle_route
    do_HEAD = handle_route
    do_POST = handle_route
    do_PUT = handle_route
    do_DELETE = handle_route


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workspace", type=Path, default=ROOT / ".runtime/workbench")
    parser.add_argument("--port", type=int, default=8924)
    args = parser.parse_args()
    service = Service(args.workspace)
    server = None
    try:
        server = Server(service, args.port)
        print(
            canonical(
                {
                    "url": f"http://127.0.0.1:{server.server_port}",
                    "pid": __import__("os").getpid(),
                }
            ).decode(),
            flush=True,
        )
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        if server:
            server.server_close()
        service.close()


if __name__ == "__main__":
    main()
