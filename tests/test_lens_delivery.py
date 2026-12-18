"""Observable outcomes of binding, deployment reconciliation and goal comparison."""

from copy import deepcopy
import json
from pathlib import Path
from shutil import copytree
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

from tools.lens.core import scan
from tools.lens.delivery import bind, impact_bindings, plan, read_model, release


ROOT = Path(__file__).resolve().parents[1]
FIXTURE = ROOT / "AtlasKit" / "examples" / "quantity"
SHA = "a" * 40
ART = "sha256:" + "1" * 64
ALT = "sha256:" + "2" * 64
NOW = "2026-04-07T19:05:00Z"


def journal(revision=SHA):
    def build(name, artifact):
        return {"id": name, "artifact": artifact, "revision": revision, "created": "2026-04-01T09:00:00Z"}

    def deployed(build_id, artifact, name, date, enabled, env="prod", audience="pilot"):
        return {"id": name, "build": build_id, "revision": revision, "artifact": artifact,
                "created": date, "environment": env, "audience": audience, "enabled": enabled}

    return {"schema": "atlas-evidence/1", "project": "Quantities", "publisher": "CI",
            "builds": [build("SAML", ART), build("Core", ALT)],
            "deployments": [
                deployed("SAML", ART, "d1", "2026-04-01T09:10:00Z", True),
                deployed("Core", ALT, "d2", "2026-04-02T09:10:00Z", False),
                deployed("SAML", ART, "d3", "2026-04-03T09:10:00Z", True),
                deployed("SAML", ART, "all", "2026-04-03T10:10:00Z", False, audience="all"),
                deployed("Core", ALT, "test", "2026-04-02T12:10:00Z", True, env="stage")],
            "runs": [{"id": "ci-3", "build": "SAML", "artifact": ART, "deployment": "d3",
                      "report": {"revision": revision, "environment": "prod", "created": "2026-04-03T09:11:00Z",
                                 "results": [{"test": "zeroRejected", "status": "passed",
                                              "steps": ["checkZero"], "checks": ["rejected"]}]}}],
            "migrations": [{"id": "m1", "name": "0001", "deployment": "d3", "revision": revision,
                            "artifact": ART, "created": "2026-04-03T09:12:00Z", "status": "applied"}]}


def selected(data, **kwargs):
    return release(data, environment="prod", audience="pilot", as_of=NOW, **kwargs)


def quantity_repo(test):
    temp = TemporaryDirectory()
    test.addCleanup(temp.cleanup)
    repo = copytree(FIXTURE, Path(temp.name) / "test quantity")

    def git(*args):
        return subprocess.check_output(["git", "-c", "user.name=Atlas", "-c", "user.email=atlas@example.org",
                                        *args], cwd=repo, text=True).strip()

    git("init", "--quiet")
    git("add", ".")
    git("commit", "-qm", "baseline")
    return repo, git


def snap():
    return scan(FIXTURE, worktree=True, cache=False)


def model():
    return read_model(FIXTURE / "atlas-v1")


def choice(action="accept", **kwargs):
    return {"actor": "QA", "reason": "Проверено вручную", "key": "test:zeroRejected",
            "decision": action, **kwargs}


class DeliveryTests(unittest.TestCase):
    def test_exact_routes(self):
        snapshot = snap()
        for source in (model(), read_model(FIXTURE / "atlas")):
            doc = bind(snapshot, source)
            by_role = {item["role"]: item for item in impact_bindings(
                snapshot, source, [i["node"] for i in doc["items"]], bindings=doc)}
            self.assertEqual(by_role["test"]["expectations"], ["rejected"])
            self.assertEqual(by_role["implement"]["step"], "checkZero")
            self.assertEqual(by_role["implement"]["requirements"], ["Q1"])
            self.assertEqual(by_role["implement"]["gaps"], ["reason"])
            self.assertEqual(doc["counts"]["resolved"], 2)
        cases = {s["id"]: s for s in bind(snapshot, ROOT / "examples" / "storefront")["scenarios"]}
        self.assertEqual([e["id"] for e in cases["sold_out"]["expectations"] if e["gap"]],
                         ["unchanged", "warning"])
        self.assertIn("add_item", cases["shopping"]["requirements"])
        self.assertEqual(cases["shopping"]["steps"][-1]["transition"], "Cart.add")

    def test_legacy_catalog(self):
        source = read_model(ROOT / "examples" / "atlas")
        snapshot = scan(ROOT, worktree=True, roots=["tests"], cache=False)
        doc = bind(snapshot, source)
        markers = {e["key"][5:]: e for e in doc["items"] if e["role"] == "test"}
        self.assertEqual(set(markers), set(source["tests"]))
        self.assertTrue(any(t.get("runner") == "playwright" for t in source["tests"].values()))
        for name, test in source["tests"].items():
            entry, marker = markers[name], test["marker"]
            self.assertEqual(entry["status"], "matched", name)
            self.assertEqual([entry[k] for k in ("path", "symbol", "line", "end")],
                             [marker[k] for k in ("path", "symbol", "start", "end")], name)
            self.assertEqual(entry["covers"], test["covers"])
        self._check_requirements(doc, markers)
        self.assertEqual(markers["qa_commit_audit"]["covers"], ["audit"])
        self.assertFalse(any(gap["scenario"] == "save_tests" for gap in doc["gaps"]))
        snapshot["nodes"] = [n for n in snapshot["nodes"] if n["id"] != markers["qa_commit_audit"]["node"]]
        self.assertEqual([g["expectation"] for g in bind(snapshot, source, base=None)["gaps"]
                          if g["scenario"] == "save_tests"], ["audit"])

    def test_git_lines(self):
        repo, git = quantity_repo(self)
        old = scan(repo, cache=False)
        file = repo / "tests" / "test_quantity.py"
        file.write_bytes(b"\n\n" + file.read_bytes())
        git("commit", "-qam", "shift")
        snapshot = scan(repo, cache=False)
        file.write_text("raise RuntimeError('working copy must stay unread')", encoding="utf-8")
        source = read_model("atlas-v1", repo=repo, ref="HEAD")
        record = bind(snapshot, source, base=old)["items"][0]
        self.assertEqual((record["line"], record["end"], record["status"]), (6, 8, "moved"))
        self.assertEqual(record["previous"]["line"], 4)
        self.assertEqual(record["previous"]["revision"], old["revision"])
        self.assertEqual(source["tests"]["zeroRejected"]["marker"]["start"], 4)
        self.assertEqual(git("diff", "--name-only"), "tests/test_quantity.py")

    def test_review(self):
        old = snap()
        current, source = deepcopy(old), model()
        symbol = next(n for n in current["nodes"] if n.get("symbol") == "test_zero")
        symbol["assertions"] = "different"
        doc = bind(current, source, base=old)
        first = doc["items"][0]
        self.assertEqual(first["status"], "review")
        self.assertIn("утверждения", first["reason"])
        self.assertEqual(doc["counts"]["gaps"], 2)
        for action, status in (("defer", "deferred"), ("reject", "rejected"), ("accept", "accepted")):
            doc = bind(current, source, history=doc, decisions=[choice(action)])
            self.assertEqual(doc["items"][0]["status"], status)
        self.assertEqual(len(doc["history"]), 3)
        self.assertEqual(doc["counts"]["gaps"], 1)
        symbol["assertions"] = "again"
        self.assertEqual(bind(current, source, history=doc)["items"][0]["status"], "review")
        with self.assertRaises(ValueError):
            bind(current, source, decisions=[choice(fingerprint=first["fingerprint"])])
        with self.assertRaises(ValueError):
            bind(current, source, history={**doc, "repo": "other"})

    def test_candidates(self):
        current, source = snap(), model()
        original = next(n for n in current["nodes"] if n.get("symbol") == "test_zero")
        current["nodes"].remove(original)
        current.update(partial=True)
        self.assertEqual(bind(current, source)["items"][0]["status"], "unknown")
        for path in ("new.py", "other.py"):
            current["nodes"].append({**original, "id": f"py:{path}::test_zero", "path": path})
        ambiguous = bind(current, source)["items"][0]
        self.assertIsNone(ambiguous["node"])
        self.assertEqual(len(ambiguous["candidates"]), 2)
        with self.assertRaises(ValueError):
            bind(current, source, decisions=[choice()])
        resolved = bind(current, source, decisions=[choice(node="py:new.py::test_zero")])
        self.assertEqual(resolved["items"][0]["path"], "new.py")
        self.assertEqual(bind(current, source, history=resolved)["items"][0]["status"], "accepted")

    def test_deployments(self):
        data = journal()
        status = selected(data)
        self.assertEqual(status["artifact"], ART)
        self.assertIs(status["available"], True)
        self.assertEqual([d["id"] for d in status["deployments"]], ["d1", "d2", "d3"])
        at = release(data, environment="prod", audience="pilot", as_of="2026-04-02T17:15:00Z")
        self.assertIs(at["available"], False)
        self.assertEqual(at["artifact"], ALT)
        self.assertIs(release(data, environment="prod", audience="all", as_of=NOW)["available"], False)
        self.assertIs(release(data, environment="stage", audience="pilot", as_of=NOW)["available"], True)
        self.assertIsNone(release(data, environment="absent")["available"])
        with self.assertRaises(ValueError):
            release(data)

    def test_evidence(self):
        data, source = journal(), model()
        earlier = deepcopy(data["runs"][0])
        earlier.update(id="prior", deployment="d1")
        earlier["report"]["created"] = "2026-04-01T09:12:00Z"
        data["runs"].append(earlier)
        current = selected(data, model=source, publisher="CI")
        self.assertEqual(current["results"][0]["checks"], ["rejected"])
        self.assertEqual([r["id"] for r in current["observations"]], ["prior", "ci-3"])
        self.assertEqual(current["migrations"][0]["status"], "applied")
        self.assertEqual(current["deployment"], "d3")
        data["runs"][0]["artifact"] = ALT
        data["migrations"][0]["revision"] = "b" * 40
        invalid = selected(data, model=source)
        self.assertEqual(invalid["results"], [])
        self.assertEqual(invalid["migrations"], [])
        self.assertIsNone(selected(data, artifact=ALT)["available"])
        data["deployments"][2]["artifact"] = ALT
        self.assertEqual(selected(data)["status"], "mismatch")

    def test_evidence_limits(self):
        data, source = journal(), model()
        self.assertEqual(selected(data, model=source, retain_days=1)["results"], [])
        self.assertEqual(selected(data, model=source, revision="b" * 40)["status"], "mismatch")
        self.assertEqual(selected(data, model=source, revision="b" * 40)["results"], [])
        with self.assertRaises(ValueError):
            selected(data, publisher="unknown")
        data["runs"][0]["report"]["results"][0]["checks"] = ["reason"]
        with self.assertRaises(ValueError):
            selected(data, model=source)
        data["runs"] = []
        self.assertEqual(selected(data, model=source)["results"], [])
        data["migrations"][0]["sql"] = "unsanitized text"
        with self.assertRaises(ValueError):
            selected(data)

    def test_plan(self):
        base = {"schema": "atlas-goal/1", "project": "Shop", "revision": "B", "items": []}
        first = {"scenario": "notify", "expectation": "subscribed", "title": "Подписка сохранена"}
        second = {"scenario": "notify", "expectation": "once", "title": "Одно уведомление"}
        target = {**base, "revision": "T", "items": [first, second]}
        now = {"schema": "atlas-bindings/1", "product": "Shop", "revision": SHA, "modelDigest": SHA,
               "dependencies": ["pkg:pypi/sender@1"], "scenarios": [
                   {"id": "notify", "rule": "v1", "implementation": "done", "expectations": [
                       {"id": "subscribed", "title": first["title"], "tests": ["persist"]},
                       {"id": "once", "title": second["title"], "tests": []}]}]}
        report = {"schema": "atlas-release/1", "project": "Shop", "revision": SHA, "available": False, "modelDigest": SHA,
                  "status": "disabled", "results": [{"test": "persist", "checks": ["subscribed"], "status": "passed"}]}
        result = plan(base, target, now, evidence=report, decision="approve", actor="owner", reason="Согласовано")
        by_id = {row["id"]: row for row in result["items"]}
        self.assertEqual(by_id["notify.once"]["result"], "unknown")
        self.assertEqual(by_id["notify.subscribed"]["result"], "passed")
        self.assertEqual(by_id["notify.subscribed"]["status"], "pending")
        self.assertEqual(result["unexpected"], ["pkg:pypi/sender@1"])
        self.assertIs(result["available"], False)
        report.update(available=True, status="deployed")
        released = plan(base, target, now, evidence=report, history=result)
        self.assertEqual([r["status"] for r in released["items"]], ["pending", "met"])
        wrong = plan(base, target, now, evidence={**report, "modelDigest": "other"})
        self.assertEqual(wrong["items"][1]["result"], "unknown")
        report["revision"] = "b" * 40
        self.assertFalse(plan(base, target, now, evidence=report)["releaseMatched"])

    def test_versions(self):
        item = dict(scenario="notify", expectation="once", title="Одно")
        def version(revision, title):
            return {"schema": "atlas-goal/1", "project": "Shop", "revision": revision,
                    "items": [{**item, "title": title}]}
        base, target, current = version("B", "Ноль"), version("T", "Одно"), version("C", "Два")
        proposal = plan(base, target, current, decision="approve", actor="BA", reason="Обещание")
        self.assertEqual(proposal["conflicts"], ["notify.once"])
        self.assertEqual(proposal["decision"], "approve")
        revised = plan(base, version("T", "Три"), current, history=proposal)
        self.assertEqual(revised["decision"], "pending")
        archived = plan(current, target, current, decision="archive", actor="BA", reason="Переезд",
                        history=proposal)
        self.assertIn("base", archived["conflicts"])
        self.assertEqual(archived["history"][0]["target"]["items"]["notify.once"]["title"], "Одно")
        self.assertEqual(archived["decision"], "archive")

    def test_cli(self):
        repo, git = quantity_repo(self)
        revision = git("rev-parse", "HEAD")
        evidence = repo.parent / "evidence.json"
        evidence.write_text(json.dumps(journal(revision)), encoding="utf-8")

        def run(*args):
            data = subprocess.check_output([sys.executable, "-B", "-m", "tools.lens", *args, "--json"],
                                           cwd=ROOT, text=True)
            return json.loads(data)

        bound = repo.parent / "bound.json"
        receipt = repo.parent / "release.json"
        self.assertEqual(run("bind", "--repo", repo, "--model", "atlas-v1", "--output", bound,
                             "--key", "test:zeroRejected", "--no-cache")["items"][0]["status"], "matched")
        self.assertEqual(run("release", "--evidence", evidence, "--model", repo / "atlas-v1",
                             "--as-of", NOW, "--environment", "prod", "--audience", "pilot",
                             "--output", receipt)["results"][0]["test"], "zeroRejected")
        decision = run("plan", "--base", bound, "--target", bound, "--current", bound,
                       "--release", receipt, "--output", repo.parent / "decision.json", "--decision", "approve",
                       "--actor", "BA", "--reason", "Сверка")
        self.assertEqual(decision["items"][0]["result"], "unknown")
        self.assertEqual(decision["items"][1]["status"], "met")
        self.assertEqual(git("status", "--short"), "")

    def test_selection(self):
        from unittest.mock import patch
        from tools.lens.__main__ import main

        repo, git = quantity_repo(self)
        path = repo / "atlas-v1" / "tests.atlas"
        before = path.read_text(encoding="utf-8")
        path.write_text(before.replace("zeroRejected", "pending"), encoding="utf-8")
        git("add", "atlas-v1/tests.atlas")
        path.write_text(before.replace("zeroRejected", "working"), encoding="utf-8")
        for action, expected in ((["view"], "zeroRejected"), (["view", "--worktree"], "working"),
                                 (["view", "--staged"], "pending"),
                                 (["scan", "--serve", "--staged"], "pending")):
            with patch("tools.lens.viewer.serve") as serve:
                self.assertEqual(main([*action, "--repo", str(repo), "--model", "atlas-v1"]), 0)
                data = serve.call_args.args[0]
                self.assertEqual(data["bindings"]["revision"], data["revision"])
                self.assertEqual(data["bindings"]["items"][0]["key"], "test:" + expected)
        with self.assertRaises(ValueError):
            read_model("../", repo=repo)

    def _check_requirements(self, doc, markers):
        case = next(row for row in doc["scenarios"] if row["id"] == "save_tests")
        self.assertEqual(case["directRequirements"], [
            {"id": "fresh_revision", "title": "Защита от перезаписи"},
            {"id": "qa_branch", "title": "Права тестировщика"},
        ])
        self.assertIn("session_access", case["relatedRequirements"])
        self.assertNotIn("session_access", markers["qa_commit"]["requirements"])
        self.assertNotIn("audit", markers["qa_commit"]["covers"])
