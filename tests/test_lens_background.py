"""Background Git projections served by the regular Atlas session endpoints."""

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
import json
from threading import Event
from unittest.mock import patch

from test_audit_api import git
from test_lens_session import API, CODE, PRIVATE, PROJECT, SERVICES, TEST, LensSessionCase
from tools import catalog
from tools.admin import Store
from tools.company import App
from tools.lens import core, projections
from tools.repo import Repo


class LensBackgroundTests(LensSessionCase):
    def lookup(self, kind="services", **options):
        # A fast, cached Git fetch would escape an elapsed-time assertion.
        with patch.object(Repo, "_run", side_effect=AssertionError("Git during lookup")) as git_call, \
                patch.object(core, "scan", side_effect=AssertionError("Scan during lookup")) as scan:
            response = self.request(API + kind, scope="all", **options)
        git_call.assert_not_called()
        scan.assert_not_called()
        return response

    def assert_status(self, response, **counts):
        status = response["index"]
        for key in ("building", "ready", "waiting", "updating", "failed"):
            self.assertEqual(status[key], counts.get(key, 0), status)
        self.assertEqual(status["total"], sum(counts.values()))
        if counts.get("ready", 0) != status["total"]:
            self.assertTrue(response["partial"])
        if status["oldest"] is not None:
            self.assertEqual(datetime.fromisoformat(status["oldest"]).utcoffset(), timedelta(0))
        return status["oldest"]

    def assert_version(self, response, sha, *, stale=False):
        row, = response["items"]
        self.assertEqual((row["revision"], row["projectRevision"]), (sha, sha))
        self.assertIs(row["stale"], stale)

    def advance(self):
        git(self.origin, "update-ref", "refs/heads/main", self.branch, self.main)

    def test_first_lookup(self):
        self.state.grant("member", PRIVATE, "viewer")
        self.login()
        cold = self.lookup()
        self.assertIsNone(self.assert_status(cold, building=2))
        self.assertEqual(cold["items"], [])
        self.assertFalse(cold["analysisPartial"])
        for pid in (PROJECT, PRIVATE):
            self.app.index.refresh(pid)
        first = self.lookup(limit=1)
        self.assertIsNone(self.assert_status(first, ready=2))
        self.assertEqual((first["total"], first["next_offset"]), (2, 1))
        self.assertTrue(first["truncated"])
        second = self.lookup(limit=1, offset=first["next_offset"])
        self.assert_status(second, ready=2)
        self.assertIsNone(second["next_offset"])
        rows = first["items"] + second["items"]
        self.assertEqual({row["project"] for row in rows}, {PROJECT, PRIVATE})
        self.assertFalse(first["partial"])
        self.assertFalse(first["analysisPartial"])
        self.assert_status(self.lookup("packages"), ready=2)
        graph = self.lookup("map")
        self.assert_status(graph, ready=2)
        self.assertEqual({n["name"] for n in graph["nodes"] if n["kind"] == "service"},
                         {"@helpdesk/code", "@private/code"})

    def test_restart(self):
        self.app.index.refresh(PROJECT)
        self.login()
        before = self.lookup()
        self.assert_status(before, ready=1)
        self.assert_version(before, self.main)
        graph = self.lookup("map")
        self.origin.rename(self.origin.with_suffix(".offline"))
        self.app = App(Store(self.state.home))
        self.assertEqual(self.lookup(), before)
        self.assertEqual(self.lookup("map"), graph)

    def test_rebuilding(self):
        self.app.index.refresh(PROJECT)
        self.login()
        self.assertEqual(self.request("head", project=PROJECT)["revision"], self.main)
        self.assert_status(self.lookup(), ready=1)
        self.advance()
        # Expire the workspace Git check without sleeping. The queue is still
        # idle: a search immediately after the head event must keep polling.
        self.app.service(PROJECT).updated = 0
        self.assertEqual(self.request("head", project=PROJECT)["revision"], self.branch)
        queued = self.lookup()
        self.assertIsNotNone(self.assert_status(queued, updating=1))
        self.assert_version(queued, self.main, stale=True)
        started, resume = Event(), Event()
        build = projections.build

        def hold(*args, **kwargs):
            started.set()
            if not resume.wait(15):
                raise AssertionError("Search blocked on a background scan")
            return build(*args, **kwargs)

        with patch.object(projections, "build", side_effect=hold), ThreadPoolExecutor(1) as pool:
            refresh = pool.submit(self.app.index.refresh, PROJECT)
            try:
                self.assertTrue(started.wait(10))
                previous = self.lookup()
                self.assertIsNotNone(self.assert_status(previous, updating=1))
                self.assert_version(previous, self.main, stale=True)
            finally:
                resume.set()
            refresh.result(timeout=15)
        current = self.lookup()
        self.assertIsNone(self.assert_status(current, ready=1))
        self.assert_version(current, self.branch)

    def test_unavailable(self):
        self.login()

        def fail():
            with self.assertLogs("atlas", level="WARNING") as logged:
                with patch.object(projections, "build", side_effect=OSError("internal-repo-address")):
                    self.app.index.refresh(PROJECT)
            self.assertNotIn("internal-repo-address", "\n".join(logged.output))
            response = self.lookup()
            self.assertNotIn("internal-repo-address", json.dumps(response))
            return response

        missing = fail()
        self.assertIsNone(self.assert_status(missing, failed=1))
        self.assertEqual(missing["items"], [])
        self.app.index.refresh(PROJECT)
        self.assert_version(self.lookup(), self.main)
        self.advance()
        previous = fail()
        self.assertIsNotNone(self.assert_status(previous, failed=1))
        self.assert_version(previous, self.main, stale=True)
        self.app.index.refresh(PROJECT)
        latest = self.lookup()
        self.assert_status(latest, ready=1)
        self.assert_version(latest, self.branch)

    def test_visibility(self):
        self.app.index.refresh(PROJECT)
        self.login()
        full = self.lookup()
        self.assertIn(CODE, json.dumps(full))
        self.assertIn(TEST, json.dumps(full))
        for role, layer, visible, hidden in (("read,read,none", "code", CODE, TEST),
                                             ("read,none,read", "tests", TEST, CODE)):
            self.state.grant("member", PROJECT, role)
            self.request(SERVICES, status=401)
            self.login()
            result = self.lookup()
            self.assert_status(result, ready=1)
            self.assertEqual(result["items"][0]["layer"], layer)
            for doc in (result, self.lookup("map")):
                self.assertIn(visible, json.dumps(doc))
                self.assertNotIn(hidden, json.dumps(doc))
        self.state.grant("member", PROJECT, "revoke")
        self.request(SERVICES, status=401)
        self.login()
        for kind in ("services", "packages", "map"):
            result = self.lookup(kind)
            self.assert_status(result)
            self.assertNotIn(PROJECT, json.dumps(result))
            self.assertNotIn(TEST, json.dumps(result))
            self.assertFalse(result["nodes" if kind == "map" else "items"])

    def test_reconfigured(self):
        self.app.index.refresh(PROJECT)
        self.login()
        self.assertIn(TEST, json.dumps(self.lookup()))
        with self.state.db() as db:
            db.execute("UPDATE projects SET tests='' WHERE id=?", (PROJECT,))
        unseen = self.lookup()
        self.assert_status(unseen, building=1)
        self.assertEqual(unseen["items"], [])
        self.assertNotIn(TEST, json.dumps(self.lookup("map")))
        # A cached Project must not refill a new scope with its old file set.
        self.app.index.refresh(PROJECT)
        limited = self.lookup()
        self.assert_status(limited, ready=1)
        self.assert_version(limited, self.main)
        self.assertIn(CODE, json.dumps(limited))
        self.assertNotIn(TEST, json.dumps(limited))

    def test_waiting(self):
        manifest = json.loads((self.state.home / "checkout/atlas/atlas.project.json").read_text())
        layers = {k: dict(repository="shared", paths=paths, source="api", base="main")
                  for k, paths in manifest["layers"].items()}
        catalog.prepare(self.state, dict(id="pending", title="API", layers=layers), "member", True)
        self.state.grant("member", "pending", "viewer")
        self.login()
        for pid in (PROJECT, "pending"):
            self.app.index.refresh(pid)
        both = self.lookup()
        self.assert_status(both, ready=1, waiting=1)
        self.assert_version(both, self.main)
        waiting = self.lookup(project="pending")
        self.assert_status(waiting, waiting=1)
        self.assertEqual(waiting["items"], [])
        ready = self.lookup(project=PROJECT)
        self.assert_status(ready, ready=1)
        self.assert_version(ready, self.main)
