"""Module boundaries must never turn a valid cross-directory call into a gap."""

from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from tools.lens import core, packages


class LargeGraphTests(unittest.TestCase):
    def test_modules(self):
        source = "py:billing/pay.py::send"
        target = "py:store/orders.py::save"
        with TemporaryDirectory() as root:
            for name, body in (("billing/pay.py", "from store.orders import save\ndef send(): save()\n"),
                               ("store/orders.py", "def save(): pass\n")):
                path = Path(root, name)
                path.parent.mkdir()
                path.write_text(body)
            scan = core.scan(root, worktree=True, cache=False)
        self.assertIn((source, target, "calls"), [(e["source"], e["target"], e["kind"]) for e in scan["edges"]])
        self.assertEqual(scan["edges"], sorted(scan["edges"], key=core.encode))
        graph = core.Graph()
        graph.edge(source, target, "calls", line=2, certainty="explicit")
        for key in (target, source):
            graph.node(key, "function", key, key.split(":", 1)[1].split("::")[0])
        graph.edge(source, target, "calls", certainty="explicit", line=2)
        graph.edge(source, target, "calls", line=3, certainty="explicit")
        doc = graph.result()
        self.assertEqual([e["line"] for e in doc["edges"]], [2, 3])
        self.assertEqual([n["id"] for n in doc["nodes"]], [source, target])
        self.assertFalse(doc["partial"])
        graph.edge(source, "missing", "calls")
        graph.edge("missing", target, "calls")
        incomplete = graph.result()
        self.assertTrue(incomplete["partial"])
        self.assertEqual(incomplete["edges"], doc["edges"])

    def test_bounds(self):
        graph = core.Graph()
        with patch.object(core, "MAX_NODES", 2), patch.object(core, "MAX_EDGES", 1):
            for name in ("left", "right", "left"):
                graph.node(name, "file", name, name + "/app.py")
            graph.edge("left", "right", "imports")
            graph.edge("left", "right", "imports")
            with self.assertRaisesRegex(ValueError, "объектов"):
                graph.node("extra", "file", "third", "other/app.py")
            with self.assertRaisesRegex(ValueError, "связей"):
                graph.edge("right", "left", "imports")
        with patch.object(core, "MAX_OUTPUT", 1024):
            with self.assertRaisesRegex(ValueError, "связей"):
                graph.edge("left", "right", "uses", operation="x" * 1024)
        self.assertEqual(len(graph.result()["edges"]), 1)

    def test_scale(self):
        # Exceed both historical limits without cloning a large test project.
        graph = core.Graph()
        count = 60001
        ids = [f"py:module{i % 64}/api.py::item{i}" for i in range(count)]
        for i, key in enumerate(ids):
            graph.node(key, "function", f"item{i}", f"module{i % 64}/api.py", digest="a" * 64)
        for i, key in enumerate(ids):
            for step in (1, 2, 3):
                graph.edge(key, ids[(i + step) % count], "calls")
        graph.node("package:db", "package", "db", "dependencies/requirements.txt", ecosystem="pypi")
        graph.edge(ids[-1], "package:db", "imports")
        snapshot = dict(schema=core.SCHEMA, repo="sample", revision="a" * 40, **graph.result())
        self.assertEqual(len(snapshot["nodes"]), count + 1)
        self.assertEqual(len(snapshot["edges"]), count * 3 + 1)
        self.assertFalse(snapshot["partial"])
        self.assertIn(dict(source=ids[-1], target=ids[0], kind="calls"), snapshot["edges"])
        hit, = packages.search(snapshot, "db")["items"]
        self.assertEqual(hit["paths"], [[ids[-1], "package:db"]])
