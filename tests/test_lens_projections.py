"""Permission-scoped background catalog documents from real bare Git trees."""

import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from test_audit_api import BRANCH, git, register_helpdesk
from tools.admin import Store, permissions
from tools.lens import core, organization, projections
from tools.service import Problem, Project


CODE = "helpdesk/intake.py"
TEST = "tests/test_flow.py"


class ProjectionTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory(prefix="Atlas catalog ")
        self.addCleanup(temp.cleanup)
        self.state = Store(Path(temp.name) / "data")
        self.other = register_helpdesk(self.state)["revision"]
        self.origin = self.state.home / "helpdesk.git"
        self.main = git(self.origin, "rev-parse", "main")

    def capture(self):
        with self.state.db() as db:
            config = db.execute("SELECT * FROM projects WHERE id='helpdesk'").fetchone()
        self.project = Project(self.state, config)
        with self.project.lock:
            repo = self.project.repo
            repo.refresh()
            branches = repo.branches()
            self.project.select(branches, "main", branches["main"])
            return projections.capture(self.project, branches, "main", branches["main"])

    def layers(self, *, api=(), second=None):
        manifest = json.loads(git(self.origin, "show", "main:atlas/atlas.project.json"))
        with self.state.db() as db:
            for name, paths in manifest["layers"].items():
                part = {"repository": "helpdesk", "paths": ["atlas/" + p for p in paths]}
                if name in api:
                    part.update(source="api", channel=name, base="main")
                    files = {path: git(self.origin, "show", "main:" + path) for path in part["paths"]}
                    db.execute("INSERT INTO publications VALUES(?,?,1,0,?)", (name, self.main, json.dumps(files)))
                elif name == "tests" and second:
                    part["repository"] = second
                    db.execute("UPDATE projects SET tests='helpdesk,tests' WHERE id='helpdesk'")
                manifest["layers"][name] = part
            db.execute("INSERT INTO layouts VALUES('helpdesk',?,'split')", (json.dumps(manifest),))

    def test_combined(self):
        with patch.object(core, "scan", wraps=core.scan) as scan:
            captured = self.capture()
            scan.assert_not_called()
            self.assertIsNone(getattr(self.project, "_lens_area", None))
            docs = projections.build(captured)
        self.assertEqual(scan.call_count, 3)
        self.assertTrue(all(call.kwargs["cache"] is False for call in scan.call_args_list))
        code, = docs["code"]
        tests, = docs["tests"]
        both, = docs["both"]
        self.assertEqual([x["service"] for x in (code, tests, both)],
                         ["@helpdesk/code", "@helpdesk/tests", "@helpdesk/code"])
        self.assertIn(CODE, {n["path"] for n in code["nodes"]})
        self.assertEqual({TEST}, {n["path"] for n in tests["nodes"]})
        self.assertTrue(all(n["testOnly"] for n in tests["nodes"]))
        self.assertNotIn(TEST, json.dumps(code))
        self.assertIn("test_duplicate", json.dumps(both))
        serialized = json.dumps(docs, ensure_ascii=False)
        for forbidden in ("helpdesk/case.py", "Принтер", "def submit", str(self.state.home),
                          '"roots"', '"digest"', '"token"', '"bindings"'):
            self.assertNotIn(forbidden, serialized)
        # Compare with Atlas reading the same revision under each actual role.
        for mask, role in (("both", "viewer"), ("code", "read,read,none"), ("tests", "read,none,read")):
            rights = permissions(role)
            actor = {"id": "helpdesk", "title": "Helpdesk", "base": "main", "rights": rights}
            live = self.project.execute("lens-index", {"id": "reader"}, rights, "main", {}, {})
            self.assertEqual(docs[mask], [organization._live(actor, s) for s in live])
        roots = {frozenset(c.kwargs["roots"]) for c in scan.call_args_list}
        self.assertIn(frozenset({TEST}), roots)
        self.assertTrue(any(CODE in paths and TEST not in paths for paths in roots))
        self.assertTrue(any(CODE in paths and TEST in paths for paths in roots))

    def test_split(self):
        # The two repositories have different files at exactly the same path.
        work = self.state.home / "checkout"
        git(work, "checkout", "-q", "main")
        (work / CODE).write_text((work / TEST).read_text())
        refs = work / "atlas/tests.atlas"
        refs.write_text(refs.read_text().replace(TEST, CODE))
        git(work, "commit", "-qam", "Move tests")
        other = self.state.home / "suites.git"
        git(work, "clone", "--bare", "-q", ".", str(other))
        self.state.register("suites", str(other), "atlas", "main")
        self.layers(second="suites")
        with patch.object(core, "scan", wraps=core.scan) as scan:
            docs = projections.build(self.capture())
        self.assertEqual(scan.call_count, 2)
        code, tests = docs["both"]
        self.assertEqual(docs["code"], [code])
        self.assertEqual(docs["tests"], [tests])
        self.assertEqual((code["repo"], tests["repo"]), ("helpdesk", "suites"))
        self.assertEqual((code["revision"], tests["revision"]), (self.main, git(other, "rev-parse", "main")))
        self.assertEqual(code["projectRevision"], tests["projectRevision"])
        self.assertNotIn(code["projectRevision"], (code["revision"], tests["revision"]))
        self.assertEqual({n["path"] for n in tests["nodes"]}, {CODE})
        self.assertIn("test_duplicate", json.dumps(tests))
        self.assertNotIn("test_duplicate", json.dumps(code))

    def test_mixed(self):
        self.layers(api={"tests"})
        with patch.object(core, "scan", wraps=core.scan) as scan:
            docs = projections.build(self.capture())
        self.assertEqual(scan.call_count, 1)
        self.assertNotIn(TEST, scan.call_args.kwargs["roots"])
        self.assertIn(CODE, scan.call_args.kwargs["roots"])
        self.assertEqual(docs["code"], docs["both"])
        self.assertEqual([], docs["tests"])
        self.assertNotIn(TEST, json.dumps(docs))

    def test_empty(self):
        self.layers(api={"code", "tests"})
        with patch.object(core, "scan", side_effect=AssertionError("unexpected full scan")):
            self.assertEqual(projections.build(self.capture()), {"both": [], "code": [], "tests": []})

    def test_frozen(self):
        captured = self.capture()
        # Only opening the technical map populates the foreground cache.
        self.project.execute("lens", {"id": "member"}, permissions("viewer"), "main", {}, {})
        work = self.state.home / "checkout"
        git(work, "rm", "-q", CODE)
        git(work, "commit", "-qm", "Remove implementation")
        git(work, "push", "-q", str(self.origin), "HEAD:main")
        updated = git(work, "rev-parse", "HEAD")
        with self.project.lock:
            branches = self.project.repo.branches()
            with self.assertRaises(Problem):
                projections.capture(self.project, branches, BRANCH, self.other)
            with self.assertRaises(Problem):
                projections.capture(self.project, branches, "main", self.other)
            # The old job must continue scanning its pinned files, even if a
            # foreground request replaces Project's scope before build starts.
            self.project._lens_area[1]["helpdesk"].refs.clear()
            self.project.repo.refresh()
            self.assertEqual(self.project.repo.branches()["main"], updated)
        with patch.object(core, "scan", wraps=core.scan) as scan:
            before, = projections.build(captured)["code"]
        self.assertTrue(all(c.args[1] == self.main for c in scan.call_args_list))
        self.assertEqual(before["revision"], self.main)
        self.assertIn(CODE, json.dumps(before))
        after, = projections.build(self.capture())["code"]
        self.assertEqual(after["revision"], updated)
        self.assertNotIn(CODE, json.dumps(after))
