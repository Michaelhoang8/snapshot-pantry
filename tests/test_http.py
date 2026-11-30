"""Real loopback HTTP checks; temporary workspaces, no Docker invocation."""

import http.client
import json
from pathlib import Path
import socket
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

from pantry.server import Handler, Server
from pantry.service import Service


class HttpTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.service = Service(Path(self.temp.name), start=False)
        self.server = Server(self.service, 0)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.provider = patch("pantry.service.provider", return_value={"fixture": True})
        self.provider.start()

    def tearDown(self):
        self.provider.stop()
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(3)
        self.service.close()
        self.temp.cleanup()

    def request(self, method, path, value=None, headers=None):
        connection = http.client.HTTPConnection(
            "127.0.0.1", self.server.server_port, timeout=4
        )
        body = json.dumps(value) if value is not None else None
        try:
            connection.request(
                method,
                path,
                body,
                {"Content-Type": "application/json", **(headers or {})},
            )
            response = connection.getresponse()
            return response.status, dict(response.getheaders()), response.read()
        finally:
            connection.close()

    def test_admission_idempotency_cancel_and_conflict_over_http(self):
        spec = {"kind": "capture", "title": "HTTP fixture", "delete_count": 20}
        status, _, body = self.request(
            "POST", "/api/jobs", spec, {"Idempotency-Key": "http-one"}
        )
        self.assertEqual(status, 201)
        ident = json.loads(body)["id"]
        self.assertEqual(
            self.request("POST", "/api/jobs", spec, {"Idempotency-Key": "http-one"})[0],
            200,
        )
        self.assertEqual(
            self.request(
                "POST",
                "/api/jobs",
                {**spec, "delete_count": 100},
                {"Idempotency-Key": "http-one"},
            )[0],
            409,
        )
        self.assertEqual(
            self.request("POST", f"/api/jobs/{ident}/cancel", {"revision": 2})[0], 409
        )
        status, _, body = self.request(
            "POST", f"/api/jobs/{ident}/cancel", {"revision": 1}
        )
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(body)["state"], "cancelled")
        self.assertEqual(self.request("GET", f"/api/jobs/{ident}/receipt")[0], 409)

    def test_host_origin_strict_json_and_unavailable_provider(self):
        self.assertEqual(
            self.request("GET", "/api/state", headers={"Host": "example.com"})[0], 400
        )
        self.assertEqual(
            self.request(
                "GET", "/api/state", headers={"Origin": "https://example.com"}
            )[0],
            403,
        )
        connection = http.client.HTTPConnection(
            "127.0.0.1", self.server.server_port, timeout=4
        )
        try:
            connection.request(
                "POST",
                "/api/jobs",
                b'{"kind":"capture","kind":"restore"}',
                {"Content-Type": "application/json", "Idempotency-Key": "duplicate"},
            )
            response = connection.getresponse()
            self.assertEqual(response.status, 400)
            self.assertIn(b"Duplicate JSON field", response.read())
        finally:
            connection.close()
        with patch(
            "pantry.service.provider",
            side_effect=RuntimeError("controlled unavailable daemon"),
        ):
            status, _, body = self.request(
                "POST",
                "/api/jobs",
                {"kind": "capture", "title": "Unavailable", "delete_count": 20},
                {"Idempotency-Key": "unavailable"},
            )
        self.assertEqual(status, 503)
        self.assertIn(b"controlled unavailable daemon", body)
        self.assertEqual(self.service.store.listing(), [])

    def test_source_download_and_head_preserve_exact_bytes(self):
        status, headers, body = self.request("GET", "/api/source/csv")
        self.assertEqual(status, 200)
        self.assertEqual(body, self.service.catalog.raw)
        self.assertIn("attachment", headers["Content-Disposition"])
        head, head_headers, head_body = self.request("HEAD", "/api/source/csv")
        self.assertEqual(head, 200)
        self.assertEqual(head_headers["Content-Length"], headers["Content-Length"])
        self.assertEqual(head_body, b"")

    def test_transformed_legacy_assets_are_routed_and_head_matches(self):
        status, headers, body = self.request("GET", "/legacy/")
        self.assertEqual(status, 200)
        self.assertIn(b"legacy-dark.css", body)
        self.assertEqual(
            self.request("HEAD", "/legacy/")[1]["Content-Length"],
            headers["Content-Length"],
        )
        script = self.request("GET", "/legacy/app.js")[2]
        self.assertIn(b"/legacy/api/", script)
        self.assertEqual(self.request("GET", "/legacy/api/state")[0], 200)

    def test_absolute_header_deadline_releases_all_admission_slots(self):
        clients = []
        with patch.object(Handler, "header_deadline", 0.18):
            try:
                for _ in range(8):
                    client = socket.create_connection(
                        self.server.server_address, timeout=2
                    )
                    client.sendall(b"GET /api/state HTTP/1.1\r\nX-Drip: ")
                    clients.append(client)
                begun = time.monotonic()
                while time.monotonic() - begun < 0.35:
                    for client in clients:
                        try:
                            client.sendall(b"x")
                        except OSError:
                            pass
                    time.sleep(0.025)
                for client in clients:
                    client.settimeout(1)
                    try:
                        self.assertEqual(client.recv(1), b"")
                    except (ConnectionAbortedError, ConnectionResetError):
                        pass  # Windows may report the closed connection as a reset.
                self.assertEqual(self.request("GET", "/api/state")[0], 200)
            finally:
                for client in clients:
                    client.close()


if __name__ == "__main__":
    unittest.main()
