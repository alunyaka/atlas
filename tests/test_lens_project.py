"""Technical maps through the real Project and its isolated bare Git caches."""

import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from test_audit_api import BRANCH, git, register_helpdesk
from tools.admin import Store, permissions
from tools.lens import core
from tools.lens.delivery import _Symbols
from tools.service import Project, Problem


CODE = "helpdesk/intake.py"
TEST = "tests/test_flow.py"


class LensProjectTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory(prefix="Atlas project ")
        self.addCleanup(temp.cleanup)
        self.state = Store(Path(temp.name) / "data")
        self.branch = register_helpdesk(self.state)["revision"]
        self.work = self.state.home / "checkout"
        self.origin = self.state.home / "helpdesk.git"
        self.base = git(self.origin, "rev-parse", "main")
        self.connect()

    def connect(self):
        with self.state.db() as db:
            config = db.execute("SELECT * FROM projects WHERE id='helpdesk'").fetchone()
        self.project = Project(self.state, config)

    def read(self, action="lens", role="viewer", branch="main", **query):
        return self.project.execute(action, {"id": "reader"}, permissions(role), branch, query, {})

    def split(self, *, api=()):
        # A second repository uses exactly the same relative path for a different file.
        git(self.work, "checkout", "-q", "main")
        (self.work / CODE).write_text((self.work / TEST).read_text())
        bindings = self.work / "atlas/tests.atlas"
        bindings.write_text(bindings.read_text().replace(TEST, CODE))
        git(self.work, "commit", "-qam", "Test suite in its own repository")
        test_commit = git(self.work, "rev-parse", "HEAD")
        other = self.state.home / "suites.git"
        git(self.work, "clone", "--bare", "-q", ".", str(other))
        self.state.register("suites", str(other), "atlas", "main")
        manifest = json.loads((self.work / "atlas/atlas.project.json").read_text())
        layers = {}
        with self.state.db() as db:
            for layer, paths in manifest["layers"].items():
                part = layers[layer] = {"repository": "suites" if layer == "tests" else "helpdesk",
                                        "paths": ["atlas/" + name for name in paths]}
                if layer in api:
                    # The exact SHA and repository are also available in Git.
                    # A published layer must still never acquire Git source access.
                    part.update(source="api", repository="helpdesk", channel=layer, base="main")
                    files = {path: git(self.origin, "show", f"main:{path}") for path in part["paths"]}
                    db.execute("INSERT INTO publications VALUES(?,?,1,0,?)", (layer, self.base, json.dumps(files)))
            spec = {"product": manifest["product"], "layers": layers}
            db.execute("INSERT INTO layouts VALUES('helpdesk',?,'split')", (json.dumps(spec),))
            db.execute("UPDATE projects SET tests='helpdesk,tests' WHERE id='helpdesk'")
        self.connect()
        return test_commit

    def test_scoped_cache(self):
        with patch.object(core, "scan", wraps=core.scan) as scan:
            index, = self.read("lens-index")
            self.assertEqual((index["revision"], index["branch"], index["layer"]), (self.base, "main", "code"))
            self.assertEqual(scan.call_args.args, (self.project.repo.cache, self.base))
            self.assertFalse(scan.call_args.kwargs["cache"])
            index["snapshot"]["nodes"].clear()
            view = self.read()
            self.assertTrue(view["snapshot"]["nodes"])
            self.assertEqual(set(scan.call_args.kwargs["roots"]), set(view["sources"]["head"]))
            self.assertNotIn("helpdesk/case.py", view["snapshot"]["roots"])
            self.assertIn(TEST, view["snapshot"]["roots"])
            self.assertEqual(scan.call_count, 1)
            code, = self.read("lens-index", role="read,read,none")
            self.assertNotIn(TEST, json.dumps(code))
            self.assertNotIn("bindings", code["snapshot"])
            self.assertEqual(scan.call_count, 2)
            tests, = self.read("lens-index", role="read,none,read")
            self.assertEqual(tests["layer"], "tests")
            self.assertEqual(tests["snapshot"]["roots"], [TEST])
            self.assertTrue(all(node["testOnly"] for node in tests["snapshot"]["nodes"]))
            self.assertEqual(scan.call_count, 3)
            changed, = self.read("lens-index", branch=BRANCH)
            self.assertEqual(changed["revision"], self.branch)
            self.assertEqual(scan.call_count, 4)
            self.assertNotIn("helpdesk/http.py", json.dumps(changed))

    def test_module_names(self):
        view = self.read(branch=BRANCH, base=self.base)
        item = next(row for row in view["snapshot"]["bindings"]["items"] if row["key"] == "implement:Intake.accept")
        self.assertEqual((item["status"], item["node"]), ("matched", "py:helpdesk/intake.py::submit"))
        self.assertEqual(item["previous"]["id"], item["node"])
        # An explicit class name wins even if it happens to match the module.
        symbols = _Symbols({"nodes": [{"kind": "method", "path": "api.py", "symbol": name}
                                       for name in ("submit", "api::submit")]})
        match, = symbols.exact("api.py", "api::submit", module=True)
        self.assertEqual(match["symbol"], "api::submit")
        self.assertFalse(symbols.exact("api.py", "other::submit", module=True))
        self.assertFalse(symbols.exact("api.py", "api::api::submit"))

    def test_compare_scope(self):
        # An unavailable source is not proof of a deletion. Its path may now
        # be a directory, so sending the union of both allowlists would leak data.
        notices = self.work / "helpdesk/notices.py"
        notices.unlink()
        notices.mkdir()
        (notices / "private.py").write_text("def confidential(): pass\n")
        triage = self.work / "helpdesk/triage.py"
        triage.write_text(triage.read_text().replace("if case.outage:", "if not case.outage:"))
        git(self.work, "add", ".")
        git(self.work, "commit", "-qm", "Revise triage")
        git(self.work, "push", "-q", str(self.origin), BRANCH)
        view = self.read(branch=BRANCH, base=self.base)
        self.assertIn("общими", view["message"])
        self.assertNotIn("private.py", json.dumps(view))
        for side in ("head", "base"):
            self.assertNotIn("helpdesk/notices.py", view["sources"][side])
        doc = view["snapshot"]
        self.assertTrue(any(row["id"] == "py:helpdesk/triage.py::classify" and row["status"] == "changed"
                            for row in doc["diff"]["changes"]))
        self.assertTrue(any(row["id"] == "py:helpdesk/intake.py::submit" for row in doc["impact"]["items"]))
        with self.assertRaises(Problem) as denied:
            self.read(base=self.branch)
        self.assertEqual(denied.exception.status, 404)

    def test_separate_repositories(self):
        test_commit = self.split()
        code = self.read()
        tests = self.read(layer="tests", revision=code["revision"])
        self.assertEqual(code["layers"], ["code", "tests"])
        self.assertNotIn(code["revision"], (self.base, test_commit))
        self.assertEqual((code["snapshot"]["revision"], tests["snapshot"]["revision"]), (self.base, test_commit))
        self.assertNotIn("test_duplicate", json.dumps(code))
        self.assertFalse(code["snapshot"]["bindings"]["testsAvailable"])
        self.assertNotIn("implement:Intake.accept", json.dumps(tests))
        for view, expected in ((code, "def submit("), (tests, "def test_duplicate(")):
            ref = view["sources"]["head"][CODE]
            source = self.read("file", revision=view["revision"], ref=ref)
            self.assertIn(expected, source["text"])
        rows = self.read("lens-index")
        self.assertEqual([(r["layer"], r["revision"]) for r in rows],
                         [("code", code["revision"]), ("tests", code["revision"])])

    def test_published_layers(self):
        self.split(api={"tests"})
        view = self.read()
        self.assertEqual(view["layers"], ["code"])
        self.assertNotIn(TEST, json.dumps(view))
        self.assertNotIn("test_duplicate", json.dumps(view))
        self.assertIsNone(self.read(layer="tests")["snapshot"])
        self.assertEqual(self.read("lens-index", role="read,none,read"), [])

    def test_empty_scope(self):
        self.split(api={"code", "tests"})
        with patch.object(core, "scan", side_effect=AssertionError("unexpected repository scan")):
            view = self.read()
            self.assertIsNone(view["snapshot"])
            self.assertTrue(view["message"])
            self.assertEqual(view["layers"], [])
            self.assertEqual(view["sources"], {"head": {}, "base": {}})
            self.assertEqual(self.read("lens-index"), [])
