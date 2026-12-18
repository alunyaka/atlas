"""Local web reader boundaries. Runs only against a generated loopback endpoint."""
from http.client import HTTPConnection
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import threading
import unittest

from tools.lens.core import scan
from tools.lens.viewer import server


class ViewerTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.path = self.root / "example.py"
        self.path.write_text("def demo(): pass")
        self.doc = scan(self.root, worktree=True)

    def host(self, root):
        http = server(self.doc, root)
        task = threading.Thread(target=http.serve_forever, kwargs=dict(poll_interval=0.01))
        task.start()
        self.addCleanup(http.server_close)
        self.addCleanup(task.join)
        self.addCleanup(http.shutdown)
        self.port = http.server_port

    def request(self, url, status, **headers):
        conn = HTTPConnection("127.0.0.1", self.port, timeout=5)
        try:
            conn.request("GET", url, headers=headers)
            response = conn.getresponse()
            self.assertEqual(response.status, status)
            self.assertIn("frame-ancestors 'none'", response.getheader("Content-Security-Policy"))
            return response.read()
        finally:
            conn.close()

    def test_source(self):
        self.host(self.root)
        addr = "/source?id=py:example.py::demo"
        self.assertEqual(json.loads(self.request(addr, 200))["text"], self.path.read_text())
        self.request("/source?id=../../.git/config", 404)
        self.request(addr + "&side=base", 404)
        self.request(addr, 403, Host="example.org")
        self.request("/snapshot.json", 403, **{"Sec-Fetch-Site": "cross-site"})
        self.assertEqual(json.loads(self.request("/snapshot.json", 200)), self.doc)
        self.host(None)
        self.request(addr, 404)

    def test_drift(self):
        self.host(self.root)
        self.path.write_text("sensitive = 42")
        self.request("/source?id=file:example.py", 404)
