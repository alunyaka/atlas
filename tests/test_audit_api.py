"""Reconcile and run imports through authenticated WSGI, without a network."""

from copy import deepcopy
import json
import os
from pathlib import Path
import secrets
import shutil
import subprocess
from tempfile import TemporaryDirectory
import time
from unittest.mock import patch

from test_company import APP_HEADER, CompanyCase, ROOT
from test_observations import demo_report
from tools.admin import Store, digest
from tools.catalog import save_repo
from tools.company import App
from tools.reconcile import collect
from tools.seed import sample


BRANCH = "atlas/review/drift"
DESK = {"project": "helpdesk", "branch": BRANCH}
ATLAS = {"project": "atlas", "branch": "main"}
WEBSITE = "https://github.com/example/helpdesk"
OLD = "tests/test_flow.py::test_unauthorized - 63:70"
PROPOSED = "tests/test_flow.py::test_unauthorized - 65:72"


def git(path, *args):
    return subprocess.check_output(
        ["git", "-c", "core.hooksPath=/dev/null", "-c", "user.name=Tester",
         "-c", "user.email=qa@example.org", *args],
        cwd=path, text=True, timeout=20,
        env={"PATH": os.environ["PATH"], "HOME": str(path.parent), "GIT_ALLOW_PROTOCOL": "file"},
    ).strip()


def prepare_helpdesk(root):
    """CI checkout used both for a Git project and for three published layers."""
    work = shutil.copytree(
        ROOT / "examples/helpdesk", root / "checkout",
        ignore=shutil.ignore_patterns(".git", "__pycache__", ".pytest_cache", ".venv"),
    )
    git(work, "init", "-q", "--template=", "-b", "main")
    git(work, "add", ".")
    git(work, "commit", "-qm", "Base")
    base = git(work, "rev-parse", "HEAD")
    git(work, "checkout", "-qb", BRANCH)
    (work / "helpdesk/http.py").write_text("@router.post('/api/reopen')\ndef reopen():\n    pass\n")
    (work / "helpdesk/legacy.sql").write_text("-- Outside the supported languages\n")
    impl = work / "atlas/implementation.atlas"
    prefix, _, suffix = impl.read_text().partition("implement Work.deny {")
    impl.write_text(prefix + suffix.split("}\n\n", 1)[1])
    tests = work / "tests/test_flow.py"
    tests.write_text(tests.read_text().replace("def test_unauthorized", "\n\ndef test_unauthorized"))
    git(work, "add", ".")
    git(work, "commit", "-qm", "Add route, drop binding and move test")
    revision = git(work, "rev-parse", "HEAD")
    layers = collect(work, revision, code=("helpdesk",), tests=("tests",), base=base)
    return work, {"project": "helpdesk", "revision": revision, "layout": "", "layers": layers}


def register_helpdesk(state):
    work, scan = prepare_helpdesk(state.home)
    origin = state.home / "helpdesk.git"
    git(work, "clone", "--bare", "-q", ".", str(origin))
    state.register("helpdesk", str(origin), "atlas", "main", "Helpdesk", "helpdesk", "tests")
    save_repo(state, {"id": "helpdesk", "edit": True, "web": WEBSITE, "provider": "github"})
    return scan


def atlas_versions(state):
    sample(state, "atlas", "Сам Atlas", audit_demo=False)  # Exercise the original v1/v2 pair with an uncovered audit.
    repo = state.home / "samples/atlas.git"
    return tuple(git(repo, "rev-parse", tag) for tag in ("demo-v1.0", "demo-v2.0"))


def bearer(state, project):
    """Provision a temporary project token, even in a server without subprocesses."""
    token = secrets.token_urlsafe(36)
    with state.db() as db:
        db.execute("UPDATE projects SET token=? WHERE id=?", (digest(token), project))
    return "Bearer " + token


def finding(view, kind, ref):
    row, = [f for f in view["findings"] if f["kind"] == kind and f["ref"] == ref]
    return row


def decision(view, row, action, reason=""):
    return {"revision": view["revision"], "layout": view["layout"], "id": row["id"],
            "fingerprint": row["fingerprint"], "action": action, "reason": reason}


class AuditApiTests(CompanyCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        retention = patch.dict(os.environ, ATLAS_RUN_RETENTION_DAYS="2")
        retention.start()
        self.addCleanup(retention.stop)
        self.state = Store(Path(tmp.name) / "data")
        self.credentials = {"name": "member", "password": secrets.token_urlsafe(20)}
        self.state.account("member", self.credentials["password"], "member@example.org")
        self.app = App(self.state)
        self.cookie = ""

    def role(self, project, role):
        self.state.grant("member", project, role)
        self.login()

    def upload(self, action, body, target, status=200, token=None):
        headers = {"HTTP_AUTHORIZATION": token or self.token, "HTTP_COOKIE": ""}
        response = self.request(action, body, status=status, headers=headers, **target)
        if status == 200:
            self.assertEqual(response, {"revision": body["revision"]})
        return response

    def scan(self):
        scan = register_helpdesk(self.state)
        self.role("helpdesk", "owner")
        self.token = bearer(self.state, "helpdesk")
        self.upload("scan", scan, DESK)
        return scan, self.request("reconcile", **DESK)

    def reports(self):
        first, second = atlas_versions(self.state)
        self.role("atlas", "owner")
        self.token = bearer(self.state, "atlas")
        return first, second

    def source(self, revision):
        return self.request("workspace", revision=revision, **ATLAS)["source"]

    def test_scan_branch(self):
        scan, view = self.scan()
        sha = scan["revision"]
        self.assertEqual(view["revision"], sha)
        route = finding(view, "route", "POST /api/reopen")
        self.assertEqual((route["path"], route["line"]), ("helpdesk/http.py", 1))
        missing = finding(view, "implementation", "Work.deny")
        self.assertEqual((missing["path"], missing["line"]), ("domain.atlas", 41))
        self.assertIsNone(missing["current"])
        self.assertIsNone(missing["url"])
        self.assertIn("closing", missing["requirements"])
        self.assertIn("wrong_team", missing["scenarios"])
        moved = finding(view, "marker", "unauthorized")
        self.assertEqual((moved["path"], moved["line"], moved["end"]), ("tests/test_flow.py", 65, 72))
        self.assertEqual((moved["current"], moved["proposed"]), (OLD, PROPOSED))
        self.assertEqual(moved["url"], f"{WEBSITE}/blob/{sha}/tests/test_flow.py#L65-L72")
        self.upload("scan", scan, DESK)
        repeated = self.request("reconcile", **DESK, revision=sha)
        self.assertEqual(repeated["findings"], view["findings"])
        self.assertEqual(len({f["id"] for f in repeated["findings"]}), len(view["findings"]))
        base = self.request("reconcile", project="helpdesk", branch="main")
        self.assertEqual(base["revision"], scan["layers"]["code"]["base"])
        self.assertEqual(base["findings"], [])
        self.assertEqual(base["layers"], {})

    def test_scan_decisions(self):
        scan, view = self.scan()
        marker = finding(view, "marker", "unauthorized")
        accept = decision(view, marker, "accept")
        reject = decision(view, marker, "reject", "Предложение требует обсуждения")
        self.role("helpdesk", "developer")
        self.authenticated("decision", accept, status=403, **DESK)
        self.role("helpdesk", "qa")
        self.request("decision", accept, status=403, headers=APP_HEADER, **DESK)
        self.authenticated("decision", reject | {"reason": "  "}, status=422, **DESK)
        self.authenticated("decision", accept | {"layout": "old"}, status=409, **DESK)
        self.authenticated("decision", accept | {"revision": scan["layers"]["tests"]["base"]},
                           status=409, **DESK)
        accepted = self.authenticated("decision", accept, **DESK)
        result = finding(accepted, "marker", "unauthorized")["decision"]
        self.assertEqual((result["action"], result["author"]), ("accept", "member"))
        self.assertTrue(result["version"])
        self.assertEqual(self.request("head", **DESK)["revision"], scan["revision"])
        self.upload("scan", scan, DESK)
        same = self.request("reconcile", **DESK)
        self.assertEqual(finding(same, "marker", "unauthorized")["decision"], result)
        reopen = decision(view, marker, "reopen")
        for stale in (accept, reject, reopen, reopen | {"previous": "outdated"}):
            self.authenticated("decision", stale, status=409, **DESK)
        previous = reopen | {"previous": result["version"]}
        opened = self.authenticated("decision", previous, **DESK)
        self.assertIsNone(finding(opened, "marker", "unauthorized")["decision"])
        rejected = self.authenticated("decision", reject, **DESK)
        next_result = finding(rejected, "marker", "unauthorized")["decision"]
        self.assertEqual(next_result["reason"], reject["reason"])
        self.assertNotEqual(next_result["version"], result["version"])
        self.authenticated("decision", previous, status=409, **DESK)

        updated = deepcopy(scan)
        tests = updated["layers"].pop("tests")
        symbol, = [s for f in tests["files"] for s in f["symbols"] if s["name"] == "test_unauthorized"]
        symbol["digest"] = "a" * 64
        self.upload("scan", updated | {"layers": {"tests": tests}}, DESK)
        new_view = self.request("reconcile", **DESK)
        changed = finding(new_view, "marker", "unauthorized")
        self.assertEqual(changed["id"], marker["id"])
        self.assertNotEqual(changed["fingerprint"], marker["fingerprint"])
        self.assertIsNone(changed["decision"])
        self.assertEqual(finding(new_view, "route", "POST /api/reopen"), finding(view, "route", "POST /api/reopen"))
        self.authenticated("decision", accept, status=409, **DESK)
        self.upload("scan", scan, DESK)
        restored = self.request("reconcile", **DESK)
        self.assertIsNone(finding(restored, "marker", "unauthorized")["decision"])
        self.assertEqual(restored["revision"], scan["revision"])

    def test_scan_scope(self):
        scan, view = self.scan()
        self.state.register("other", str(self.state.home / "helpdesk.git"), "atlas", "main")
        self.upload("scan", scan, DESK, 401, bearer(self.state, "other"))
        self.upload("scan", scan | {"revision": scan["layers"]["code"]["base"]}, DESK, 409)
        self.upload("scan", scan | {"layout": "stale"}, DESK, 409)
        invalid = deepcopy(scan)
        invalid["layers"]["code"]["files"] = []
        invalid["layers"]["tests"]["files"][0]["body"] = "private-content"
        self.upload("scan", invalid, DESK, 422)
        self.assertEqual(self.request("reconcile", **DESK), view)
        for shown, role, hidden in (("tests", "read,none,read", "helpdesk/http.py"),
                                    ("code", "read,read,none", "tests/test_flow.py")):
            self.role("helpdesk", role)
            public = self.request("reconcile", **DESK)
            self.assertEqual(list(public["layers"]), [shown])
            self.assertFalse(public["layers"][shown]["editable"])
            self.assertEqual({f["layer"] for f in public["findings"]}, {shown})
            self.assertNotIn(hidden, json.dumps(public))
        self.role("helpdesk", "guest")
        self.request("reconcile", **DESK, status=403)

    def test_pipeline_observations(self):
        work, scan = prepare_helpdesk(self.state.home)
        commit = scan["revision"]
        folder = work / "atlas"
        manifest = json.loads((folder / "atlas.project.json").read_text())
        parts = {k: {"source": "api", "repository": "shared", "base": "main", "paths": paths}
                 for k, paths in manifest["layers"].items()}
        target = {"project": "desk", "branch": "main"}
        self.state.admin("member")
        self.login()

        def publish(layer, seq, sha):
            files = {path: (folder / path).read_text() for path in parts[layer]["paths"]}
            body = {"files": files, "branch": "main", "repository": "shared", "sequence": seq, "commit": sha}
            headers = {"HTTP_AUTHORIZATION": "Bearer " + keys[layer], "HTTP_COOKIE": ""}
            return self.request("publish", body, project="desk", layer=layer, headers=headers)

        with patch("subprocess.Popen", side_effect=AssertionError("Git must not run on the server")):
            self.assertEqual(self.request("catalog")["repositories"], [])
            self.authenticated("save-project", {"id": "desk", "title": "Desk", "layers": parts})
            version = self.request("catalog")["projects"][0]["version"]
            keys = {}
            for layer in parts:
                key = {"project": "desk", "action": "issue", "layer": layer, "version": version}
                keys[layer] = self.authenticated("layer-key", key)["token"]
                publish(layer, 1, commit)
            self.token = bearer(self.state, "desk")
            source = self.request("workspace", **target)["source"]
            revision = source["revision"]
            self.assertNotEqual(revision, commit)
            self.assertEqual(source["layout"], version)
            self.assertEqual(set(source["access"].values()), {"read"})
            identity = {"project": "desk", "revision": revision, "layout": version}
            scan.update(identity)
            self.upload("scan", scan, target)
            wrong = deepcopy(scan)
            wrong["layers"]["tests"]["commit"] = scan["layers"]["tests"]["base"]
            self.upload("scan", wrong, target, 409)
            result = {"test": "unauthorized", "status": "passed", "checks": ["retained", "silent"],
                      "steps": ["received", "ranked", "assigned", "escalated", "paged", "denied"]}
            report = identity | {"created": "2026-03-31T12:00:00Z", "environment": "CI", "results": [result]}
            self.upload("run", report | {"revision": commit}, target, 404)
            self.upload("run", report, target)
            self.app = App(Store(self.state.home))
            view = self.request("reconcile", **target)
            finding(view, "route", "POST /api/reopen")
            finding(view, "implementation", "Work.deny")
            marker = finding(view, "marker", "unauthorized")
            self.assertEqual(marker["proposed"], PROPOSED)
            self.assertEqual(view["layers"]["tests"]["commit"], commit)
            self.assertTrue(view["layers"]["tests"]["editable"])
            accept = decision(view, marker, "accept")
            updated = self.authenticated("decision", accept, **target)
            self.assertEqual(finding(updated, "marker", "unauthorized")["decision"]["action"], "accept")
            original = self.request("workspace", **target)["source"]
            self.assertEqual(original["access"]["tests"], "read")
            self.assertFalse(original["writable"])
            self.assertEqual(original["report"]["revision"], revision)
            self.assertEqual(original["report"]["results"], [result])
            self.authenticated("create", identity, status=403, **target)

            # The tests commit is unchanged. Advancing analysis still changes the whole snapshot.
            publish("analysis", 2, scan["layers"]["code"]["base"])
            current = self.request("workspace", **target)["source"]
            self.assertNotEqual(current["revision"], revision)
            self.assertEqual(current["layers"]["tests"]["sha"], commit)
            self.assertIsNone(current["report"])
            self.assertEqual(current["run"], 0)
            self.assertEqual(self.request("reconcile", **target)["findings"], [])
            historical = self.request("reconcile", revision=revision, **target)
            self.assertFalse(historical["layers"]["tests"]["editable"])
            self.assertEqual(finding(historical, "marker", "unauthorized")["decision"]["action"], "accept")
            self.authenticated("decision", accept, status=409, **target)

    def test_run_versions(self):
        first, second = self.reports()
        report = demo_report(first)
        self.upload("run", report, ATLAS)
        data = self.source(first)
        self.assertEqual(data["report"]["ciUrl"], "https://ci.example.org/runs/42")
        result = data["report"]["results"][0]
        self.assertEqual((result["test"], result["status"]), ("qa_commit", "passed"))
        self.assertEqual(result["outcomes"], {k: "passed" for k in ("scope", "denied", "published", "conflict")})
        self.assertEqual(set(result["trace"]), {"scenario", "rows"})
        self.assertEqual(result["trace"]["scenario"], "save_tests")
        rows = result["trace"]["rows"]
        error, = [r for r in rows if r.get("number") == "5.1"]
        self.assertEqual((error["status"], error["durationMs"]), ("error", 12))
        self.assertEqual([r["kind"] for r in rows if r.get("number") == "6.1"], ["matched", "repeat"])
        self.assertEqual([r["kind"] for r in rows if r.get("number") == "6.2"], ["unknown"])
        other = self.source(second)
        self.assertNotEqual(first, second)
        self.assertEqual(other["run"], 0)
        self.assertIsNone(other["report"])
        self.assertEqual(self.source(first)["report"], data["report"])

        legacy = {key: report[key] for key in ("revision", "created", "environment")}
        legacy["results"] = [{k: result[k] for k in ("test", "status", "steps", "checks")}]
        self.upload("run", legacy, ATLAS)
        replacement = self.source(first)
        self.assertGreater(replacement["run"], data["run"])
        self.assertEqual(replacement["report"], legacy)
        self.assertNotIn("ciUrl", replacement["report"])
        self.assertNotIn("trace", replacement["report"]["results"][0])

    def test_run_visibility(self):
        first, second = self.reports()
        report = demo_report(first)
        self.upload("run", report, ATLAS)
        original = self.source(first)
        self.assertIn("trace", original["report"]["results"][0])
        self.upload("run", report | {"project": "other"}, ATLAS, 409)
        self.upload("run", report | {"layout": "old"}, ATLAS, 409)
        private = "private-value-never-stored"
        unsafe = deepcopy(report)
        unsafe["results"][0]["trace"]["operations"][0]["headers"] = {"authorization": private}
        unbound = deepcopy(report)
        unbound["results"][0]["outcomes"]["audit"] = "passed"
        for invalid in (unsafe, unbound, report | {"ciUrl": "https://ci.example.org/job?key=" + private}):
            error = self.upload("run", invalid, ATLAS, 422)
            self.assertNotIn(private, json.dumps(error))
        self.assertEqual(self.source(first)["run"], original["run"])
        self.assertNotIn(private, json.dumps(self.source(first)["report"]))
        with self.state.db() as db:
            self.assertFalse(any(private in row for row in db.iterdump()))
        for role in ("read,none,read", "read,read,none", "guest"):
            self.role("atlas", role)
            comparison = self.request("compare", project="atlas", leftRevision=first, rightRevision=second)
            for view in (self.source(first), comparison["left"]["source"]):
                if role == "read,none,read":
                    self.assertEqual(view["run"], original["run"])
                    visible = view["report"]["results"][0]
                    self.assertEqual(visible["status"], "passed")
                    self.assertNotIn("trace", visible)
                    self.assertNotIn("durationMs", json.dumps(view["report"]))
                else:
                    self.assertIsNone(view["report"])
                    self.assertEqual(view["run"], 0)

    def test_run_retention(self):
        first, second = self.reports()
        report = demo_report(first) | {"created": "2000-01-01T00:00:00Z"}
        self.upload("run", report, ATLAS)
        fresh = self.source(first)
        self.assertEqual(fresh["report"]["created"], report["created"])
        self.assertTrue(fresh["report"]["results"][0]["trace"]["rows"])
        self.upload("run", demo_report(second), ATLAS)
        with self.state.db() as db:
            db.execute("UPDATE runs SET received=? WHERE revision=?", (int(time.time()) - 3 * 86400, first))
        expired = self.source(first)
        self.assertEqual(expired["run"], 0)
        self.assertIsNone(expired["report"])
        self.app = App(Store(self.state.home))
        self.assertIsNone(self.source(first)["report"])
        self.assertEqual(self.source(second)["report"]["revision"], second)
        with self.state.db() as db:
            self.assertEqual([row[0] for row in db.execute("SELECT revision FROM runs")], [second])
