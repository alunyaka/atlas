"""Static inventory and same-version reconciliation. No network or application imports."""

from unittest.mock import patch
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

from tools.atlas import load
from tools.reconcile import collect, inspect_python, reconcile, validate_scan
from tools.service import Problem


ROOT = Path(__file__).resolve().parents[1]
HELPDESK = ROOT / "examples/helpdesk"
AREAS = {"code": ("helpdesk",), "tests": ("tests",)}


def python_file(path, source, code=True):
    status, symbols, routes = inspect_python(source.encode(), code)
    return dict(path=path, status=status, symbols=symbols, routes=routes)


def layer(name, *files):
    return dict(commit=("a" if name == "code" else "b") * 40, base=None,
                roots=list(AREAS[name]), exclude=[], files=list(files))


def one(rows, kind, ref):
    row, = [r for r in rows if r["kind"] == kind and r["ref"] == ref]
    return row


class ReconcileTests(unittest.TestCase):
    def checkout(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.work = shutil.copytree(HELPDESK, Path(tmp.name) / "src",
                                    ignore=shutil.ignore_patterns(".git", "__pycache__", ".pytest_cache", ".venv"))
        self.git("init", "--template=", "-q", "-b", "main")
        return self.commit()

    def git(self, *args):
        return subprocess.check_output(
            ["git", "-c", "core.hooksPath=/dev/null", "-c", "user.name=CI", "-c", "user.email=ci@example.org", *args],
            cwd=self.work, text=True, timeout=10,
            env={"PATH": os.environ["PATH"], "HOME": str(self.work.parent), "GIT_ALLOW_PROTOCOL": ""},
        ).strip()

    def commit(self):
        self.git("add", ".")
        self.git("commit", "-qm", "snapshot")
        return self.git("rev-parse", "HEAD")

    def test_pinned_inventory(self):
        base = self.checkout()
        module = self.work / "helpdesk/http.py"
        sentinel = self.work.parent / "executed"
        module.write_text(
            f"open({str(sentinel)!r}, 'w').close()\n"
            "POST = {'logout'}\nGET = ['list']\n"
            "@app.route('/article', methods=['POST', 'GET'])\ndef submit(): pass\n"
            "class Tickets:\n    @router.post('/api/reopen')\n    async def reopen(self): pass\n"
            "@router.get(dynamic)\ndef read(): pass\n"
            "@router.get('/api/private?key=secret')\ndef invalid(): pass\n"
        )
        (self.work / "helpdesk/linked.py").symlink_to("http.py")
        (self.work / "helpdesk/other.js").write_text("no Python")
        (self.work / "helpdesk/broken.py").write_text("if :")
        (self.work / "helpdesk/big.py").write_bytes(b" " * (1024 * 1024 + 1))
        (self.work / "tests/generated").mkdir()
        (self.work / "tests/generated/test_skip.py").write_text("def test_skipped(): pass")
        sha = self.commit()
        self.git("replace", sha, base)
        module.write_text("def uncommitted(): pass")
        raw = subprocess.check_output([
            sys.executable, "-B", "-m", "tools.reconcile", "--repo", self.work,
            "--project", "desk", "--commit", sha, "--code", "helpdesk", "--tests", "tests",
            "--exclude", "tests/generated",
        ], cwd=ROOT, timeout=10)
        doc = json.loads(raw)
        self.assertEqual((doc["revision"], doc["layout"]), (sha, ""))
        self.assertEqual(doc["layers"], collect(self.work, sha, **AREAS, exclude=("tests/generated",)))
        code, tests = doc["layers"]["code"], doc["layers"]["tests"]
        files = {f["path"]: f for f in code["files"]}
        self.assertFalse(sentinel.exists())
        self.assertNotIn(b"secret", raw)
        self.assertNotIn(b"uncommitted", raw)
        self.assertNotIn(b"test_skipped", raw)
        self.assertEqual(code["exclude"], [])
        self.assertEqual(tests["exclude"], ["tests/generated"])
        for path, state in (("linked.py", "skipped"), ("other.js", "unsupported"),
                            ("broken.py", "invalid"), ("big.py", "large")):
            item = files["helpdesk/" + path]
            self.assertEqual((item["status"], item["symbols"], item["routes"]), (state, [], []))
        source = files["helpdesk/http.py"]
        self.assertIn(("Tickets.reopen", "method"), {(s["name"], s["kind"]) for s in source["symbols"]})
        self.assertEqual({(r["method"], r["path"]) for r in source["routes"]}, {
            ("POST", "/api/reopen"), ("GET", "/article"), ("POST", "/article"),
            ("GET", "/api/list"), ("POST", "/api/logout"),
        })
        self.assertEqual(sum(s["kind"] == "test" for f in tests["files"] for s in f["symbols"]), 6)
        for ref in ("HEAD", sha[:10], self.git("rev-parse", "HEAD^{tree}")):
            with self.assertRaises(Problem):
                collect(self.work, ref, **AREAS)
        with self.assertRaises(Problem):
            collect(self.work, base, **AREAS, base=sha)
        with self.assertRaises(Problem):
            collect(self.work, sha, code=["tests"], tests=["tests/generated"])

    def test_branch_drift(self):
        base = self.checkout()
        self.git("checkout", "-qb", "atlas/review/drift")
        (self.work / "helpdesk/http.py").write_text("@app.post('/api/reopen')\ndef reopen(): pass\n")
        impl = self.work / "atlas/implementation.atlas"
        before, _, after = impl.read_text().partition("implement Work.deny {")
        impl.write_text(before + after.split("}", 1)[1])
        tests = self.work / "tests/test_flow.py"
        tests.write_text(tests.read_text().replace("def test_unauthorized", "\n\ndef test_unauthorized"))
        head = self.commit()
        model = load(self.work / "atlas")
        layers = collect(self.work, head, base=base, **AREAS)
        findings = reconcile(model, layers)
        self.assertEqual(findings, reconcile(model, collect(self.work, head, base=base, **AREAS)))
        self.assertEqual(len({f["id"] for f in findings}), len(findings))
        self.assertFalse(any(f["kind"] in ("changed", "assertions", "missing_symbol") for f in findings))
        route = one(findings, "route", "POST /api/reopen")
        self.assertEqual((route["path"], route["line"], route["symbol"]), ("helpdesk/http.py", 1, "reopen"))
        missing = one(findings, "implementation", "Work.deny")
        self.assertEqual((missing["path"], missing["line"], missing["current"]), ("domain.atlas", 41, None))
        self.assertEqual((missing["requirements"], missing["scenarios"]), (["closing"], ["wrong_team"]))
        self.assertNotIn(str(self.work), json.dumps(findings))
        marker = one(findings, "marker", "unauthorized")
        self.assertEqual((marker["line"], marker["end"]), (65, 72))
        self.assertEqual(marker["current"], "tests/test_flow.py::test_unauthorized - 63:70")
        self.assertEqual(marker["proposed"], "tests/test_flow.py::test_unauthorized - 65:72")
        for allowed, hidden in (("code", "tests"), ("tests", "implements")):
            restricted = {k: v for k, v in model.items() if k != hidden}
            self.assertEqual(reconcile(restricted, {allowed: layers[allowed]}),
                             [f for f in findings if f["layer"] == allowed])
        bindings = self.work / "atlas/tests.atlas"
        bindings.write_text(bindings.read_text().replace(marker["current"], marker["proposed"]))
        fresh = collect(self.work, self.commit(), base=base, **AREAS)
        remaining = reconcile(load(self.work / "atlas"), fresh)
        self.assertEqual({f["id"] for f in remaining}, {f["id"] for f in findings if f != marker})

    def test_semantic_review(self):
        base = self.checkout()
        source = self.work / "helpdesk/work.py"
        source.write_text("\n" + source.read_text().replace("if team != case.team:", "if team == 'private-value':"))
        tests = self.work / "tests/test_flow.py"
        tests.write_text(tests.read_text().replace("accepted is False", "accepted == 'private-assertion'"))
        layers = collect(self.work, self.commit(), **AREAS, base=base)
        findings = reconcile(load(self.work / "atlas"), layers)
        changed = one(findings, "changed", "Work.deny")
        self.assertIn("closing", changed["requirements"])
        self.assertIn("wrong_team", changed["scenarios"])
        self.assertEqual(changed["symbol"], "resolve")
        check = one(findings, "assertions", "unauthorized")
        self.assertEqual(check["scenarios"], ["wrong_team"])
        self.assertEqual(check["requirements"], ["closing"])
        moved = next(s for f in layers["code"]["files"] for s in f["symbols"] if s["name"] == "tick")
        self.assertEqual(moved["digest"], moved["before"])
        self.assertFalse(any(f["symbol"] == "tick" for f in findings))
        self.assertNotRegex(json.dumps([layers, findings]), "private-value|private-assertion|accepted ==|case.team")

    def test_validate_scan(self):
        identity = dict(project="desk", revision="d" * 40, layout="layered")
        commits = {"code": "a" * 40, "tests": "b" * 40}
        code = python_file("helpdesk/http.py", "@router.get('/api/status')\ndef status(): pass")
        tests = python_file("tests/unit.py", "class Suite:\n  def test_check(self): assert True", False)
        layers = {"code": layer("code", code), "tests": layer("tests", tests)}
        doc = dict(**identity, layers=layers)

        def validate(data):
            return validate_scan(data, **identity, commits=commits)

        self.assertEqual(validate(doc), layers)
        self.assertEqual(validate(dict(**identity, layers={"tests": layers["tests"]})), {"tests": layers["tests"]})
        for owner, key, value in (
            (doc, "revision", "b" * 40), (doc, "project", "other"), (doc, "layout", "stale"),
            (doc, "raw", "secret"), (layers["tests"], "commit", "a" * 40),
            (layers["code"], "roots", ["help"]), (layers["code"], "exclude", ["helpdesk/http.py"]),
            (layers["code"], "files", [code, code]), (code, "path", "helpdesk/../tests/hidden.py"),
            (code, "status", "skipped"), (code["routes"][0], "path", "/api/status?token=secret"),
            (code["routes"][0], "method", "get"), (code["routes"][0], "line", True),
            (tests["symbols"][1], "end", 1), (tests["symbols"][0], "start", 0),
            (tests["symbols"][0], "digest", "bad"), (tests["symbols"][0], "body", "secret"),
            (tests["symbols"][0], "before", "a" * 64), (tests, "routes", code["routes"]),
        ):
            with self.subTest(key=key), patch.dict(owner, {key: value}):
                with self.assertRaises(Problem) as failure:
                    validate(doc)
                self.assertIn(failure.exception.status, (409, 422))
                self.assertNotIn("secret", str(failure.exception))

    def test_blind_spots(self):
        model = load(HELPDESK / "atlas")
        model["implements"]["Work.deny"]["status"] = "planned"
        self.assertEqual(reconcile(model, {}), [])
        opaque = dict(path="helpdesk/work.py", status="invalid", symbols=[], routes=[])
        extra = python_file("helpdesk/intake.py", "def submit(): pass\ndef reopen(): pass")
        unseen = python_file("tests/extra.py", "def test_added(): pass\ndef helper(): pass", False)
        duplicate = python_file("tests/test_flow.py", "def test_unauthorized(): pass\ndef test_unauthorized(): pass", False)
        self.assertEqual(duplicate["status"], "ambiguous")
        findings = reconcile(model, {"code": layer("code", opaque, extra), "tests": layer("tests", unseen, duplicate)})
        self.assertFalse(any(f["kind"] in ("missing_symbol", "marker") or f["proposed"] for f in findings))
        self.assertEqual(one(findings, "implementation", "Work.deny")["current"], "planned")
        self.assertIn("description", one(findings, "handler", "reopen")["requirements"])
        self.assertEqual([f["ref"] for f in findings if f["kind"] == "test"], ["test_added"])
        known = python_file("helpdesk/intake.py", "@app.get('/api/list')\ndef list_all(): pass")
        model["implements"]["Intake.accept"]["calls"] = {"browse": "GET /api/list"}
        findings = reconcile(model, {"code": layer("code", known)})
        self.assertFalse(any(f["kind"] == "route" for f in findings))
        self.assertEqual(one(findings, "missing_symbol", "Intake.accept")["symbol"], "helpdesk.intake.submit")
