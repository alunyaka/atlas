"""HTTP-контракт локального просмотрщика Atlas."""

import json
import unittest
from http.client import HTTPConnection
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
from unittest.mock import patch

from tools import web
from tools.atlas import load


class WebTests(unittest.TestCase):
    def setUp(self):
        work = TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.root = Path(work.name)
        self.project = self.root / "project"
        self.project.mkdir()
        self.domain = self.project / "domain.atlas"
        self.domain.write_text('atlas "0.1" product Shop "Магазин"', encoding="utf-8")
        self.assets = self.root / "web"
        self.assets.mkdir()
        for obj, attr, replacement in [(web, "WEB_DIR", self.assets),
                                       (web.Handler, "log_message", lambda *args: None)]:
            change = patch.object(obj, attr, replacement)
            change.start()
            self.addCleanup(change.stop)

    def start(self, **source):
        server = web.AtlasServer(("127.0.0.1", 0), self.project, **source)
        self.address = server.server_address
        worker = Thread(target=server.serve_forever, kwargs={"poll_interval": 0.01})
        worker.start()
        self.addCleanup(server.server_close)
        self.addCleanup(worker.join)
        self.addCleanup(server.shutdown)

    def request(self, path, status=200, method="GET"):
        conn = HTTPConnection(*self.address, timeout=3)
        try:
            conn.request(method, path)
            response = conn.getresponse()
            self.assertEqual(response.status, status)
            return response.headers, response.read()
        finally:
            conn.close()

    def test_model_refresh_and_recovery(self):
        self.start()
        headers, body = self.request("/api/model")
        self.assertEqual(headers.get_content_type(), "application/json")
        self.assertEqual(headers["Cache-Control"], "no-store")
        self.assertEqual(json.loads(body), load(self.project))
        self.domain.write_text('atlas "0.1"', encoding="utf-8")
        error = json.loads(self.request("/api/model", 422)[1])
        self.assertEqual(set(error), {"error"})
        self.assertIn("product", error["error"])
        self.domain.write_text('atlas "0.1" product New "Новый"', encoding="utf-8")
        self.assertEqual(json.loads(self.request("/api/model")[1])["product"]["id"], "New")

    def test_source(self):
        for source in [{}, {"branch": "feature/cart", "revision": "beef42"}]:
            with self.subTest(source=source):
                self.start(**source)
                expected = {"branch": None, "revision": None} | source
                self.assertEqual(json.loads(self.request("/api/source")[1]), expected)

    def test_assets_and_head(self):
        self.start()
        (self.assets / "index.html").write_bytes(b"Atlas")
        for path in ["/", "/index.html?version=1"]:
            self.assertEqual(self.request(path)[1], b"Atlas")
        (self.assets / "fonts").mkdir()
        (self.assets / "fonts/ui.woff2").write_bytes(b"font")
        headers, body = self.request("/fonts/ui.woff2")
        self.assertEqual(headers.get_content_type(), "font/woff2")
        self.assertEqual(body, b"font")
        headers, body = self.request("/fonts/ui.woff2", method="HEAD")
        self.assertEqual(headers["Content-Length"], "4")
        self.assertEqual(body, b"")

    def test_only_public_assets(self):
        self.start()
        (self.project / "private.js").write_bytes(b"private")
        (self.assets / "link.js").symlink_to(self.project / "private.js")
        (self.assets / "alias").symlink_to(self.project, target_is_directory=True)
        (self.assets / "images").mkdir()
        (self.assets / ".hidden.js").write_bytes(b"hidden")
        for url in ["/link.js", "/alias/private.js", "/images/", "/.hidden.js",
                    "/../project/private.js", "/%2e%2e%2fproject/private.js",
                    "/project/domain.atlas", "/api/other", "/%00.js"]:
            with self.subTest(url=url):
                self.request(url, 404)

    def test_writes_are_rejected(self):
        self.start()
        original = self.domain.read_bytes()
        for method in ["POST", "PUT", "PATCH", "DELETE"]:
            with self.subTest(method=method):
                self.request("/api/model", 405, method)
        self.assertEqual(self.domain.read_bytes(), original)
