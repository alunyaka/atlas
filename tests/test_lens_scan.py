"""Public contracts of read-only Git scanning."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from tools.lens.core import scan


class ScanTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name) / "new repo"
        self.root.mkdir()
        self.git("init", "--template=", "-q")
        self.module = self.root / "app.py"
        self.module.write_text("""
from pathlib import Path
Path('ran').touch()
@router.get('/api/cart')
def cart():
    return render()
def render(): pass
class Tests:
    def helper(self): pass
    def test_cart(self): self.helper()
""", encoding="utf-8")
        self.git("add", ".")
        self.git("commit", "-qm", "initial")

    def git(self, *args):
        return subprocess.check_output(["git", "-c", "core.hooksPath=/dev/null", "-c", "user.name=Atlas",
            "-c", "user.email=atlas@example.org", *args], cwd=self.root, text=True).strip()

    def test_inventory(self):
        launcher = Path(__file__).resolve().parents[1] / "atlas"
        result = subprocess.check_output([sys.executable, "-B", launcher, "scan", "--json"], cwd=self.root)
        doc = json.loads(result)
        self.assertFalse(doc["partial"])
        self.assertIn("GET /api/cart", {n["name"] for n in doc["nodes"]})
        self.assertEqual([(n["symbol"], n["line"]) for n in doc["nodes"] if n["kind"] == "test"],
                         [("Tests::test_cart", 10)])
        links = [(e["source"], e["target"]) for e in doc["edges"] if e["kind"] == "calls"]
        self.assertIn(("py:app.py::Tests::test_cart", "py:app.py::Tests::helper"), links)
        self.assertIn(("route:app.py::GET /api/cart::cart", "py:app.py::cart"), links)
        self.assertIn(("py:app.py::cart", "py:app.py::render"), links)
        self.assertNotIn(b"touch()", result)
        self.assertEqual(self.git("status", "--porcelain"), "")

    def test_limits(self):
        (self.root / "syntax.py").write_text("if :")
        (self.root / "twice.py").write_text("def f(): pass\ndef f(): pass")
        (self.root / "link.py").symlink_to("app.py")
        (self.root / "large.py").write_bytes(b" " * (2 * 1024**2 + 1))
        self.git("add", ".")
        doc = scan(self.root, staged=True)
        self.assertTrue(doc["partial"])
        self.assertTrue({"invalid", "ambiguous", "large"} <= {i["code"] for i in doc["issues"]})
        self.assertIn("link.py", {i["path"] for i in doc["issues"]})
        self.assertIn("py:app.py::render", {e["target"] for e in doc["edges"]})

    def test_inputs(self):
        self.module.write_text("def staged(): pass")
        self.git("add", ".")
        self.module.write_text("def working(): pass")
        for options, name in (({}, "cart"), ({"staged": True}, "staged"), ({"worktree": True}, "working")):
            doc = scan(self.root, **options)
            self.assertIn(name, [n["name"] for n in doc["nodes"]])
        self.assertEqual(self.git("show", ":app.py"), "def staged(): pass")
        self.assertEqual(self.module.read_text(), "def working(): pass")
        with self.assertRaises(ValueError):
            scan(self.root, "unknown-ref")

    def test_cache(self):
        cache = self.root.parent / "cache"
        with patch.dict(os.environ, XDG_CACHE_HOME=str(cache)):
            doc = scan(self.root)
            cached = next(cache.glob("atlas/snapshots/*.json"))
            stored = json.loads(cached.read_text())
            stored["snapshot"]["nodes"] = []
            cached.write_text(json.dumps(stored))
            self.assertEqual(scan(self.root), doc)
            self.assertTrue(json.loads(cached.read_text())["snapshot"]["nodes"])
            other = scan(self.root, roots=["missing"])
            self.assertTrue(other["partial"])
            self.assertFalse(other["nodes"])

    def test_javascript(self):
        (self.root / "app.js").write_text(
            "// function comment() {}\nexport async function go() {\n"
            "  function nested() {}\n  return `literal } ${1 + 1}`\n}\n")
        doc = scan(self.root, worktree=True)
        functions = [n for n in doc["nodes"] if n.get("language") == "javascript"]
        self.assertEqual([(n["name"], n["line"], n["end"]) for n in functions], [("go", 2, 5)])

    def test_inclusions(self):
        for path, text in {"requirements.txt": "-r local/base.txt", "local/base.txt": "-c pins.in\nrequests",
                           "local/pins.in": "requests==2.32.0", "local/private.txt": "token"}.items():
            f = self.root / path
            f.parent.mkdir(exist_ok=True)
            f.write_text(text)
        files = {n["path"] for n in scan(self.root, worktree=True)["nodes"] if n["kind"] == "file"}
        self.assertIn("local/pins.in", files)
        self.assertNotIn("local/private.txt", files)
        restricted = scan(self.root, worktree=True, roots=["requirements.txt"])
        self.assertTrue(restricted["partial"])
        self.assertNotIn("local/base.txt", {n["path"] for n in restricted["nodes"]})
