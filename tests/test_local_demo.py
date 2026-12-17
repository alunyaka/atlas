"""Run the local setup against a real HTTP server, SQLite and local Git samples."""

import io
import os
import secrets
import sys
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
from unittest.mock import patch
from wsgiref.simple_server import WSGIRequestHandler, make_server

from tools import local_demo
from tools.admin import Store, digest
from tools.company import App


class QuietHandler(WSGIRequestHandler):
    def log_message(self, *args):
        pass


class LocalDemoTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.state = Store(Path(temp.name))
        server = make_server("127.0.0.1", 0, App(self.state, secure=False), handler_class=QuietHandler)
        worker = Thread(target=server.serve_forever, kwargs={"poll_interval": 0.01})
        worker.start()
        self.addCleanup(server.server_close)
        self.addCleanup(worker.join)
        self.addCleanup(server.shutdown)
        self.api = local_demo.LocalAtlas(server.server_port)
        self.password = secrets.token_urlsafe(20)

    def setup_demo(self, check=False, answers=None, add_storefront=False, add_atlas=False):
        output = io.StringIO()
        answers = [self.password] * 2 if answers is None else answers
        with redirect_stdout(output), patch("getpass.getpass", side_effect=answers):
            local_demo.run(self.state, self.api, check, add_storefront=add_storefront, add_atlas=add_atlas)
        self.assertIn("OK · Atlas · demo", output.getvalue())
        self.assertNotIn(self.password, output.getvalue())

    def test_requires_explicit_local_mode(self):
        for missing in ("ATLAS_LOCAL_DEMO", "ATLAS_HTTP_LOCAL"):
            env = {"ATLAS_LOCAL_DEMO": "1", "ATLAS_HTTP_LOCAL": "1", missing: "0"}
            with patch.dict(os.environ, env), patch.object(sys, "argv", ["local_demo"]):
                with self.assertRaisesRegex(SystemExit, "compose.demo.yaml"):
                    local_demo.main()

    def test_bad_input_and_check_do_not_create_accounts(self):
        for answers in (["short"], [self.password, "mismatch"]):
            with self.assertRaises(SystemExit):
                self.setup_demo(answers=answers)
        with self.assertRaisesRegex(SystemExit, "без --check"):
            self.setup_demo(check=True, answers=[])
        with self.state.db() as db:
            self.assertIsNone(db.execute("SELECT id FROM users").fetchone())
            self.assertIsNone(db.execute("SELECT id FROM projects").fetchone())

    def test_sources_roles_and_safe_rerun(self):
        self.setup_demo()
        self.api.login(self.password)
        session = self.api.call("/api/session")
        self.assertTrue(session["administrator"])
        self.assertEqual(
            {p["id"] for p in session["projects"]},
            {"helpdesk", "marketplace", "market-ci", "storefront", "atlas"},
        )
        shop = self.api.call("/api/workspace?project=storefront")
        self.assertIn("Market", shop["model"]["components"])
        self.assertIn("tests:add_to_korzina", shop["source"]["sources"])
        ref = shop["source"]["references"]["add_to_korzina"]
        self.assertTrue(ref["sample"])
        self.assertTrue(ref["url"].endswith("/examples/storefront/tests/test_add_to_korzina.py#L35-L74"))
        support = self.api.call("/api/workspace?project=helpdesk")["source"]
        market = self.api.call("/api/workspace?project=marketplace")["source"]
        mixed = self.api.call("/api/workspace?project=market-ci")
        self.assertEqual(set(support["access"].values()), {"edit"})
        self.assertEqual(set(market["access"].values()), {"read"})
        self.assertEqual(mixed["source"]["access"], {"analysis": "edit", "code": "read", "tests": "read"})
        self.assertEqual({v["sha"] for v in mixed["source"]["layers"].values()}, {market["revision"]})
        self.assertEqual(len(mixed["model"]["scenarios"]["late_duplicate"]["steps"]), 7)
        self.assertIsNone(mixed["source"]["report"])
        with self.state.db() as db:
            self.assertIsNone(db.execute("SELECT 1 FROM layer_keys").fetchone())
        # User changes and new keys must survive both ways of checking an existing demo.
        key = self.api.call(
            "/api/layer-key",
            dict(action="issue", project="market-ci", layer="tests", version=mixed["source"]["layout"]),
        )["token"]
        self.api.call("/api/logout", {})
        self.state.grant("demo", "helpdesk", "viewer")
        for check in (True, False):
            self.setup_demo(check=check, answers=[self.password])
        with self.state.db() as db:
            self.assertEqual(db.execute("SELECT token FROM layer_keys").fetchone()[0], digest(key))
            self.assertEqual(db.execute("SELECT COUNT(*) FROM publications").fetchone()[0], 2)
            self.assertIsNone(db.execute("SELECT id FROM sessions").fetchone())
        self.api.login(self.password)
        access = self.api.call("/api/workspace?project=helpdesk")["source"]["access"]
        self.assertEqual(set(access.values()), {"read"})

    def test_upgrade_an_existing_demo_without_changing_other_projects(self):
        samples = {k: v for k, v in local_demo.SAMPLES.items() if k not in ("storefront", "atlas")}
        with patch.object(local_demo, "SAMPLES", samples):
            self.setup_demo()
        self.setup_demo(check=True)
        with self.assertRaisesRegex(SystemExit, "401"):
            self.setup_demo(answers=["wrong password"], add_storefront=True)
        self.assertFalse((self.state.home / "samples/storefront.git").exists())
        self.setup_demo(add_storefront=True, add_atlas=True)
        self.state.grant("demo", "storefront", "viewer")
        self.setup_demo(add_storefront=True, add_atlas=True)
        self.api.login(self.password)
        demo = self.api.call("/api/workspace?project=atlas")
        self.assertIn("tests:qa_commit", demo["source"]["sources"])
        self.assertTrue(demo["source"]["references"]["qa_commit"]["url"].endswith("#L380-L395"))
        versions = self.api.call("/api/history?project=atlas")
        self.assertEqual({tag["name"] for tag in versions["tags"]}, {"demo-v1.0", "demo-v2.0"})
        diff = self.api.call("/api/compare?project=atlas&leftBranch=atlas/demo/baseline&rightBranch=main")
        baseline = diff["left"]["model"]["tests"]
        current = diff["right"]["model"]["tests"]
        self.assertEqual(set(current), set(baseline) | {"report_by_sha"})
        self.assertNotIn("report_by_sha", baseline)
        self.assertTrue({"css_sources", "language_choice", "compare_browser", "annotation_reader"} <= current.keys())
        local_only = ('tests/browser_canvas.py', 'tests/browser_journeys.py', 'tests/test_placements.py')
        available = {t for t, row in current.items() if row["marker"]["path"] not in local_only}
        self.assertEqual(available, demo["source"]["references"].keys())
        self.assertTrue({"compare_versions", "annotations", "code_filter", "interface_language",
                         "model_integrity"} <= demo["model"]["requirements"].keys())
        for test, data in current.items():
            marker = data["marker"]
            if test in available:
                link = demo["source"]["references"][test]
                self.assertTrue(link["url"].endswith("/{path}#L{start}-L{end}".format(**marker)), test)
            self.assertIn(f"tests:{test}", demo["source"]["sources"])
        for ref in demo["model"]["implements"]:
            self.assertIn("code:" + ref, demo["source"]["sources"])
        self.assertIn("uploadReport", {c["id"] for c in diff["changes"]})
        view = self.api.call("/api/workspace?project=storefront")["source"]["access"]
        self.assertEqual(set(view.values()), {"read"})

    def test_resume_handles_keys_left_before_and_after_upload(self):
        # Simulate loss of the HTTP connection right after publication, before revocation.
        call = self.api.call

        def interrupt(path, body=None, **kwargs):
            if path == "/api/layer-key" and body["action"] == "revoke":
                raise ConnectionResetError
            return call(path, body, **kwargs)

        with patch.object(self.api, "call", side_effect=interrupt):
            with self.assertRaises(ConnectionResetError):
                self.setup_demo()
        self.api.login(self.password)
        project = next(p for p in call("/api/catalog")["projects"] if p["id"] == "market-ci")
        self.assertTrue(project["publications"]["code"]["hasKey"])
        call(
            "/api/layer-key",
            dict(action="issue", project="market-ci", layer="tests", version=project["version"]),
        )
        call("/api/logout", {})
        with self.assertRaisesRegex(SystemExit, "401"):
            self.setup_demo(answers=["wrong password"])
        self.setup_demo(answers=[self.password])
        with self.state.db() as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM publications").fetchone()[0], 2)
            self.assertIsNone(db.execute("SELECT 1 FROM layer_keys").fetchone())
