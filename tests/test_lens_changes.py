"""Revision, reachability, policy and CLI tests. All mutable fixtures are local repositories."""

import json
from datetime import datetime, timezone
import os
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

from tools.lens.changes import diff, impact
from tools.lens.changes_policy import check
from tools.lens.core import scan


ROOT = Path(__file__).resolve().parents[1]
CALLER = "py:api.py::public"
TARGET = "py:api.py::internal"
CALL = {"id": "boundary", "kind": "forbidden-call", "owner": "platform", "block": True,
        "caller": "py:api.py::*", "target": TARGET, "alternative": "Use the public API"}
SCOPE = {"id": "plan", "kind": "scope", "owner": "catalog", "allow": ["product/*"]}


def policy(*rules, exceptions=()):
    return {"schema": "atlas-policy/1", "rules": list(rules), "exceptions": list(exceptions)}


def node(key, *, kind="function", path="api.py", **extra):
    return dict(id=key, name=key.split("::")[-1], kind=kind, path=path, line=1, end=1, **extra)


def edge(source, target, kind="calls", **extra):
    return dict(source=source, target=target, kind=kind, **extra)


def snapshot(nodes, edges=(), **extra):
    return {"schema": "atlas-scan/1", "repo": "demo", "revision": "a" * 40, "profile": "default",
            "roots": ["."], "analyzer": "1", "partial": False, "nodes": nodes, "edges": list(edges),
            "issues": [], **extra}


class ChangesTests(unittest.TestCase):
    def repo(self):
        temp = TemporaryDirectory(prefix="Atlas changes ")
        self.addCleanup(temp.cleanup)
        self.project = Path(temp.name)
        self.git("init", "-q")
        self.git("config", "user.name", "Atlas")
        self.git("config", "user.email", "atlas@localhost")
        return self.project

    def git(self, *args):
        result = subprocess.run(["git", *args], cwd=self.project, check=True, timeout=15,
                                capture_output=True, text=True)
        return result.stdout.strip()

    def commit(self):
        self.git("add", ".")
        self.git("-c", "commit.gpgsign=false", "commit", "-qm", "fixture")
        return self.git("rev-parse", "HEAD")

    def cli(self, *args, code=0):
        env = dict(os.environ, XDG_CACHE_HOME=str(self.project / ".cache"))
        run = subprocess.run([sys.executable, "-B", "-m", "tools.lens", *args, "--repo", self.project,
                              "--json", "--no-cache"], cwd=ROOT, env=env, timeout=30,
                             capture_output=True, text=True)
        self.assertEqual(run.returncode, code, (run.stderr + run.stdout)[:1200])
        self.assertNotIn("Traceback", run.stderr)
        return json.loads(run.stdout) if code != 2 else run.stderr

    def test_semantic_diff(self):
        source = self.repo() / "test_app.py"
        source.write_text("def test_same():\n    assert 1\n\ndef test_edit():\n    assert 2\n")
        base = self.commit()
        source.write_text("\n\ndef test_same():\n    assert 1\n\ndef test_edit(n=3):\n    assert n\n")
        head = self.commit()
        result = self.cli("diff", base[:10], "HEAD")
        self.assertEqual((result["base"], result["head"]), (base, head))
        rows = {r["id"]: r for r in result["changes"]}
        moved = rows["py:test_app.py::test_same"]
        self.assertEqual((moved["status"], moved["before"]["line"], moved["after"]["line"]),
                         ("relocated", 1, 3))
        edited = rows["py:test_app.py::test_edit"]
        self.assertEqual(edited["status"], "changed")
        self.assertTrue({"signature", "body", "assertions"} <= set(edited["fields"]))
        compact = self.cli("diff", base, "--hide-relocations")
        self.assertEqual(compact["counts"]["relocated"], 1)
        self.assertNotIn(moved["id"], [r["id"] for r in compact["changes"]])
        self.assertTrue(self.cli("diff", "missing-branch", code=2))

    def test_moves(self):
        start = node("old::save", digest="one")
        end = node("new::save", digest="one", path="new.py")
        split = node("old::publish", digest="two")
        options = [node("old::publish_order", digest="three"), node("old::publish_lines", digest="four")]
        report = diff(snapshot([start, split]), snapshot([end, *options]))
        moved, = [r for r in report["changes"] if r["status"] == "moved"]
        self.assertEqual((moved["before"], moved["after"], moved["certainty"]), (start, end, "candidate"))
        removed, = [r for r in report["changes"] if r["status"] == "removed"]
        self.assertEqual(removed["before"], split)
        self.assertCountEqual(removed["candidates"], [n["id"] for n in options])
        self.assertEqual(report["counts"]["added"], 2)

    def test_partial(self):
        before = snapshot([node("a"), node("b")], [edge("a", "b")])
        after = snapshot([node("a")], partial=True)
        report = diff(before, after)
        self.assertTrue(report["partial"])
        self.assertEqual(report["changes"][0]["status"], "unknown")
        self.assertEqual(report["edges"][0]["status"], "unknown")
        for key in ("roots", "profile", "analyzer", "repo", "excluded"):
            with self.subTest(key=key), self.assertRaises(ValueError):
                diff(before, {**after, key: "different"})
        # A known SQL limitation does not erase the result of a successful Python parse.
        parsed = snapshot([node("a", language="python")], partial=True,
                          issues=[{"code": "sql", "path": "api.py", "reason": "unknown table"}])
        new = snapshot([*parsed["nodes"], node("b", language="python")])
        self.assertEqual(diff(parsed, new)["counts"], {"added": 1})
        parsed["issues"][0]["code"] = "invalid"
        self.assertEqual(diff(parsed, new)["counts"], {"unknown": 1})

    def test_consumers(self):
        source = self.repo() / "test_plugins.py"
        direct = "".join(f"    def test_{i}(self):\n        self.begin()\n" for i in range(7))
        source.write_text("class PluginTests:\n    def begin(self):\n        return 0\n" + direct)
        base = self.commit()
        source.write_text(source.read_text().replace("return 0", "return 1") +
                          "    def test_new(self):\n        self.begin()\n"
                          "    def external(self):\n        self.begin()\n"
                          "    def test_extra(self):\n        self.external()\n")
        self.commit()
        result = self.cli("impact", base, "--focus", "PluginTests.begin")
        rows = [item for item in result["items"] if item["kind"] == "test"]
        old = [row for row in rows if row["status"] == "existing"]
        self.assertEqual(len(old), 7)
        self.assertTrue(all(r["degree"] == "direct" and r["side"] == "both" for r in old))
        self.assertEqual([(r["name"], r["degree"], r["side"]) for r in rows if r["status"] == "added"],
                         [("PluginTests.test_new", "direct", "head"), ("PluginTests.test_extra", "indirect", "head")])
        self.assertFalse(result["truncated"])
        self.assertEqual(result["bindings"], [])
        for row in rows:
            for path in row["paths"]:
                self.assertEqual(path["ids"][-1], row["id"])
                self.assertEqual(path["ids"][0], result["roots"][0])
                self.assertEqual(list(zip(path["ids"][1:], path["ids"])),
                                 [(e["source"], e["target"]) for e in path["edges"]])

    def test_removed(self):
        before = snapshot([node("api"), node("a"), node("b")],
                          [edge("a", "api"), edge("b", "a"), edge("a", "b")])
        after = snapshot([node("a"), node("b")], [edge("b", "a"), edge("a", "b")])
        result = impact(before, after, focus="api")
        self.assertEqual([(i["id"], i["side"]) for i in result["items"]], [("a", "base"), ("b", "base")])
        self.assertEqual(result["items"][1]["paths"][0]["ids"], ["api", "a", "b"])
        self.assertFalse(result["truncated"])
        for option in ({"depth": 1}, {"limit": 1}):
            self.assertTrue(impact(before, after, focus="api", **option)["truncated"])
        with self.assertRaises(ValueError):
            impact(before, after, focus="missing")

    def test_bindings(self):
        repo = self.repo()
        shutil.copytree(ROOT / "examples/storefront", repo, dirs_exist_ok=True,
                        ignore=shutil.ignore_patterns("__pycache__"))
        (repo / "catalog.py").write_text("def add_to_korzina():\n    return True\n")
        rev = self.commit()
        report = self.cli("impact", rev, "--focus", "add_to_korzina", "--model", ".")
        cases = {b["scenario"]: b for b in report["bindings"] if b["role"] == "implement"}
        self.assertEqual(set(cases), {"shopping", "sold_out"})
        self.assertEqual(cases["shopping"]["tests"], ["add_to_korzina"])
        self.assertEqual(cases["sold_out"]["tests"], [])
        self.assertCountEqual(cases["sold_out"]["gaps"], ["warning", "unchanged"])
        self.assertEqual(cases["sold_out"]["status"], "unknown")
        from tools.lens.delivery import read_model
        model = read_model(".", repo=repo, ref=rev)
        for key in ("Cart.add", "Cart.unavailable"):
            model["implements"][key]["source"] = "catalog.py"
        data = scan(repo, rev, cache=False)
        rows = impact(data, data, focus="add_to_korzina", model=model)["bindings"]
        self.assertEqual({r["transition"]: r["status"] for r in rows},
                         {"Cart.add": "matched", "Cart.unavailable": "matched"})

    def test_policy(self):
        nodes = [node(CALLER), node(TARGET)]
        base = snapshot(nodes)
        state = snapshot(nodes + [node("file:api.py", kind="file")], [edge(CALLER, TARGET, line=21)])
        rules = policy(SCOPE, CALL)
        local = check(base, state, rules)
        self.assertEqual(local["counts"], {"warning": 2})
        ci = check(base, state, rules, ci=True)
        self.assertEqual(ci["_exit"], 1)
        self.assertEqual(ci["counts"], {"blocked": 1, "warning": 1})
        blocked = ci["findings"][1]
        self.assertEqual((blocked["owner"], blocked["source"]["path"], blocked["edge"]["line"], blocked["fix"]),
                         ("platform", "api.py", 21, CALL["alternative"]))
        for flag in ("partial", "candidate"):
            sample = {**state, "partial": True} if flag == "partial" else {
                **state, "edges": [edge(CALLER, TARGET, certainty="candidate")]}
            self.assertNotIn("_exit", check(base, sample, rules, ci=True))
        failure = {**state, "partial": True, "issues": [{"code": "error", "path": "api.py", "reason": "failed"}]}
        outcome = check(base, failure, rules, ci=True, require_complete=True)
        self.assertEqual((outcome["dataStatus"], outcome["requiredFailed"], outcome["_exit"]), ("error", True, 1))
        self.assertNotIn("blocked", outcome["counts"])

    def test_expiry(self):
        before = snapshot([])
        after = snapshot([node("file:api.py", kind="file")])
        exception = {"rule": "plan", "object": "file:api.py", "author": "owner", "reason": "temporary",
                     "expires": "2026-02-01T10:00:00+00:00"}
        rule = {**SCOPE, "block": True}

        def verify(hour, waiver):
            return check(before, after, policy(rule, exceptions=[waiver]), ci=True,
                         now=datetime(2026, 2, 1, hour, tzinfo=timezone.utc))

        self.assertEqual(verify(9, exception)["counts"], {"excepted": 1})
        self.assertEqual(verify(9, {**exception, "object": "file:other.py"})["_exit"], 1)
        self.assertEqual(verify(10, exception)["_exit"], 1)
        self.assertTrue(verify(11, exception)["findings"][0]["expired"])
        for field in ("author", "reason", "expires"):
            with self.assertRaises(ValueError):
                verify(9, {**exception, field: ""})

    def test_dependency(self):
        pkg = node("package", kind="package", path="requirements.txt", ecosystem="pypi", requested="==1.0",
                   resolved="1.0", profiles=["run"], scope="runtime")
        manifest = node("manifest", kind="manifest", path="requirements.txt")
        image = node("image", kind="image", path="Dockerfile", profile="run")
        edges = [edge("image", "manifest", "installs"), edge("manifest", "package", "declares")]
        rules = policy({"kind": "dependency", "id": "old", "name": "package", "ecosystem": "pypi",
                        "scope": "runtime", "profile": "run", "versions": ["1.0"], "owner": "release", "block": True})

        def verify(package):
            return check(snapshot([]), snapshot([package, manifest, image], edges), rules, ci=True)

        violation = verify(pkg)
        self.assertEqual(violation["_exit"], 1)
        self.assertEqual(violation["findings"][0]["edges"], edges[::-1])
        self.assertEqual(verify({**pkg, "profiles": ["test"]})["findings"], [])
        self.assertEqual(verify({**pkg, "scope": "dev"})["findings"], [])
        unknown = verify({**pkg, "resolved": None})
        self.assertEqual(unknown["dataStatus"], "incomplete")
        self.assertNotIn("_exit", unknown)

    def test_event(self):
        event = node("order", kind="contract", path="event.proto", contractType="message", version="v1")
        updated = {**event, "version": "v2"}
        rules = policy({"id": "bus", "kind": "event", "version": "v1", "name": "order",
                        "owner": "orders", "block": True})
        before = snapshot([event, node("billing")], [edge("billing", "order", "consumes")])
        report = check(before, snapshot([updated]), rules, ci=True)
        self.assertEqual(report["_exit"], 1)
        self.assertEqual(report["findings"][0]["consumers"], ["billing"])
        self.assertEqual(report["findings"][0]["nextVersion"], "v2")
        unknown = check(snapshot([event]), snapshot([updated]), rules, ci=True)
        self.assertEqual(unknown["counts"], {"unknown": 1})
        self.assertNotIn("_exit", unknown)

    def test_staged_ci(self):
        repo = self.repo()
        source = repo / "api.py"
        source.write_text("def internal():\n    return 1\n\ndef public():\n    return 0\n")
        rules = repo / "rules.json"
        rules.write_text(json.dumps(policy(CALL)))
        base = self.commit()
        source.write_text(source.read_text().replace("return 0", "return internal()"))
        self.git("add", "api.py")
        source.write_text(source.read_text().replace("return internal()", "return 2"))
        files = [source.read_bytes(), rules.read_bytes()]
        tree = self.git("write-tree")
        staged = self.cli("check", "--policy", "rules.json", "--staged")
        self.assertEqual((staged["head"], staged["counts"]), (tree, {"warning": 1}))
        self.assertEqual(self.cli("check", "--policy", "rules.json")["findings"], [])
        self.assertEqual([source.read_bytes(), rules.read_bytes()], files)
        self.assertEqual(self.git("write-tree"), tree)
        rules.write_text(json.dumps(policy()))
        self.git("add", "rules.json")
        self.git("-c", "commit.gpgsign=false", "commit", "-qm", "candidate")
        head = self.git("rev-parse", "HEAD")
        checked = self.cli("check", "--ci", "--base", base, "--head", head, "--policy", "rules.json", code=1)
        self.assertEqual(checked["policyRevision"], base)
        self.assertEqual(checked["findings"][0]["edge"], staged["findings"][0]["edge"])
        self.assertEqual(checked["head"], head)
        self.assertNotIn("_text", checked)
        self.assertTrue(self.cli("check", "--ci", "--base", base, "--head", head, code=2))

        # Reuse the repository with a reviewed policy for two new boundaries.
        event = {"id": "event", "kind": "event", "name": "shop.v1.CartChanged", "version": "v1",
                 "consumer": "shipping", "owner": "catalog", "block": True}
        dependency = {"id": "xml", "kind": "dependency", "name": "xmlsec", "versions": ["1.3.18"],
                      "profile": "saml", "scope": "runtime", "ecosystem": "pypi", "owner": "auth", "block": True}
        rules.write_text(json.dumps(policy(event, dependency)))
        proto = repo / "events.proto"
        proto.write_text('syntax = "proto3"; package shop.v1; message CartChanged { int64 order = 1; }')
        export = repo / "atlas-dependencies.json"
        graph = {"schema": "atlas-dependencies/1", "profile": "test", "artifactDigest": "a" * 64,
                 "packages": [{"id": "lib", "ecosystem": "pypi", "name": "xmlsec", "version": "1.3.18"}]}
        export.write_text(json.dumps(graph))
        base = self.commit()
        ci = ("check", "--ci", "--base", base, "--policy", "rules.json", "--head")
        self.assertEqual(self.cli(*ci, base)["findings"], [])
        proto.unlink()
        export.write_text(json.dumps({**graph, "profile": "saml"}))
        report = self.cli(*ci, self.commit(), code=1)
        self.assertEqual(report["counts"], {"blocked": 2})
        removed, restricted = report["findings"]
        self.assertEqual((removed["revision"], removed["consumers"]), (base, ["shipping"]))
        self.assertEqual(restricted["artifactDigest"], "sha256:" + "a" * 64)
        self.assertEqual(restricted["edges"][0]["source"], "manifest:atlas-dependencies.json")
