"""Incremental and cold graphs must agree, including after dependencies change."""
import json
from pathlib import Path
import sqlite3
import subprocess
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
import zlib

from tools.lens import core, javascript, python_index, schema_sources


class IncrementalTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory(prefix="Atlas parse ")
        self.addCleanup(temp.cleanup)
        self.repo = Path(temp.name) / "project"
        self.repo.mkdir()
        self.cache = self.repo.parent / "cache" / "blobs.sqlite"
        self.git("init", "--template=", "-q")

    def git(self, *args):
        return subprocess.check_output(
            ["git", "-c", "core.hooksPath=/dev/null", "-c", "user.name=Atlas",
             "-c", "user.email=atlas@example.org", *args], cwd=self.repo, text=True
        ).strip()

    def commit(self, files):
        for path, text in files.items():
            dest = self.repo / path
            dest.parent.mkdir(parents=True, exist_ok=True)
            if text is None:
                dest.unlink()
            else:
                dest.write_text(text, encoding="utf-8")
        self.git("add", "-A")
        self.git("commit", "-qm", "fixture")

    def incremental(self, hits, misses, **options):
        stats = {}
        doc = core.scan(self.repo, cache=False, blob_cache=self.cache, cache_stats=stats, **options)
        self.assertEqual(stats, dict(hits=hits, misses=misses, writes=misses))
        return doc

    def metadata(self):
        db = sqlite3.connect(self.cache)
        try:
            return b"\n".join(zlib.decompress(row[0][32:]) for row in db.execute("SELECT data FROM facts"))
        finally:
            db.close()

    def test_paths(self):
        class Counted(list):
            reads = 0

            def __iter__(self):
                self.reads += 1
                return super().__iter__()

        wanted = Counted(f"src/{i:05d}.py" for i in range(5000))
        tree = dict.fromkeys(wanted + ["other/app.py"])
        result, missing = core._selection(tree, [], wanted, core.Graph())
        self.assertFalse(missing)
        self.assertEqual(result, wanted)
        self.assertLessEqual(wanted.reads, 2)
        self.commit({"src/app.py": "", "src/other.py": "", "src2/app.py": "", "src/sub/code.py": ""})
        self.assertEqual([n["path"] for n in self.incremental(0, 1, roots=["src/app.py"])["nodes"]],
                         ["src/app.py"])
        roots = ["src", "src/app.py", "src/sub", "gone"]
        doc = self.incremental(1, 2, roots=roots)
        self.assertEqual(doc, core.scan(self.repo, cache=False, roots=roots))
        self.assertEqual({n["path"] for n in doc["nodes"]}, {"src/app.py", "src/other.py", "src/sub/code.py"})
        self.assertEqual([i["path"] for i in doc["issues"]], ["gone"])

    def test_python(self):
        self.commit({"src/pay.py": "def pay(): pass",
                     "src/user.py": "from .pay import pay\ndef save(): pay()"})
        initial = self.incremental(0, 2)
        self.assertTrue(any(e["kind"] == "calls" and e["target"] == "py:src/pay.py::pay" for e in initial["edges"]))
        self.commit({"src/pay.py": "def cancel(): pass"})
        with patch.object(python_index, "_parse", wraps=python_index._parse) as parser:
            updated = self.incremental(1, 1)
        self.assertEqual([c.args[1] for c in parser.call_args_list], ["src/pay.py"])
        self.assertEqual(updated, core.scan(self.repo, cache=False))
        self.assertFalse(any(e["kind"] == "calls" for e in updated["edges"]))
        self.commit({"src/pay.py": None})
        removed = self.incremental(1, 0)
        self.assertEqual(removed, core.scan(self.repo, cache=False))
        self.assertFalse(any(e["kind"] == "imports" for e in removed["edges"]))

    def test_identity(self):
        text = "def read(): pass"
        self.commit({"a/one.py": text, "b/one.py": text})
        self.incremental(0, 1, roots=["a"])
        restricted = self.incremental(0, 1, roots=["b"])
        self.assertNotIn("a/one.py", json.dumps(restricted))
        with patch.object(core, "ANALYZER", "changed-for-test"):
            self.incremental(0, 2)
        (self.repo / "a/one.py").write_text("def staged(): pass")
        self.git("add", "a/one.py")
        (self.repo / "a/one.py").write_text("def saved(): pass")
        staged = self.incremental(1, 1, staged=True)
        self.assertEqual(staged, core.scan(self.repo, cache=False, staged=True))
        self.assertIn("staged", [n["name"] for n in staged["nodes"]])
        work = self.incremental(0, 2, worktree=True)
        self.assertIn("saved", [n["name"] for n in work["nodes"]])
        self.assertEqual(work, self.incremental(2, 0, worktree=True))
        self.assertEqual(self.incremental(2, 0), core.scan(self.repo, cache=False))

    def test_javascript(self):
        self.commit({"main.mjs": "export async function go() { return 'SENSITIVE' }",
                     "dup.js": "function f() {}\nfunction f() {}",
                     "bad.py": "if :"})
        first = self.incremental(0, 3)
        self.assertEqual({i["code"] for i in first["issues"]}, {"ambiguous", "invalid"})
        self.assertNotIn(b"SENSITIVE", self.metadata())
        with patch.object(javascript, "javascript_spans", side_effect=AssertionError), \
                patch.object(python_index, "_parse", side_effect=AssertionError):
            self.assertEqual(first, self.incremental(3, 0))
        self.commit({"dup.js": "function f() {}"})
        self.assertEqual(self.incremental(2, 1), core.scan(self.repo, cache=False))

    def test_sources(self):
        self.commit({"web/package.json": '{"dependencies":{"lib":"2.1.0"}}',
                     "web/view.tsx": 'import x from "lib"; function go() { return x(); }',
                     "View.java": 'class View { void save() { setJdbcUrl("jdbc:mysql://SENSITIVE"); } }',
                     "Task.scala": 'object Task { def run() = { println("SENSITIVE") } }'})
        first = self.incremental(0, 3)
        self.assertTrue(any(e["kind"] == "imports" for e in first["edges"]))
        self.assertNotIn(b"SENSITIVE", self.metadata())
        self.commit({"web/package.json": '{"dependencies":{"other":"2.1.0"}}'})
        with patch.object(schema_sources, "Syntax", side_effect=AssertionError):
            doc = self.incremental(3, 0)
        self.assertEqual(doc, core.scan(self.repo, cache=False))
        self.assertFalse(any(e["kind"] == "imports" for e in doc["edges"]))
        self.assertTrue(any(n["kind"] == "technology" and n["name"] == "mysql" for n in doc["nodes"]))

    def test_sql(self):
        self.commit({"001.sql": "CREATE TABLE items(id INTEGER); CREATE TABLE foods(id INTEGER);",
                     "models.py": 'class Product:\n    __tablename__ = "items"',
                     "query.py": '''from models import Product
def list_all(db):
    имя = ("SELECT * FROM items "
           "WHERE key='SENSITIVE'")
    db.execute(имя)
    db.query(Product)
'''})
        initial = self.incremental(0, 2)
        self.assertNotIn(b"SENSITIVE", self.metadata())
        self.assertEqual({e["evidence"] for e in initial["edges"] if e["kind"] == "reads"}, {"sql", "orm"})
        self.commit({"models.py": 'class Product:\n    __tablename__ = "foods"'})
        doc = self.incremental(1, 1)
        self.assertEqual(doc, core.scan(self.repo, cache=False))
        self.assertEqual({(e["evidence"], e["target"].split("::")[-1]) for e in doc["edges"]
                          if e["kind"] == "reads"}, {("sql", "items"), ("orm", "foods")})
        self.commit({"001.sql": "CREATE TABLE foods(id INTEGER);"})
        self.assertEqual(self.incremental(2, 0), core.scan(self.repo, cache=False))

    def test_failure(self):
        self.commit({"code.py": "def get(): pass"})
        original = self.incremental(0, 1)
        db = sqlite3.connect(self.cache)
        try:
            with db:
                db.execute("UPDATE facts SET data=?", (b"bad",))
        finally:
            db.close()
        self.assertEqual(self.incremental(0, 1), original)
        self.assertEqual(self.incremental(1, 0), original)
        self.cache.write_bytes(b"not sqlite")
        self.assertEqual(core.scan(self.repo, cache=False, blob_cache=self.cache), original)
        self.assertEqual(core.scan(self.repo, cache=False, blob_cache=self.repo / "db.sqlite"), original)
        self.assertEqual(self.git("status", "--porcelain"), "")
