"""Integration contracts for operator measurements, Git demos and API-only layers."""

import json
import os
import subprocess
import sys
import unittest
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from tools import catalog, pipeline
from tools.admin import Store, permissions
from tools.evidence import import_evidence, local_project, read_json, snapshot_identity
from tools.repo import MAX_FILE
from tools.seed import sample

ROOT = Path(__file__).resolve().parents[1]
DEFECT = {"id": "SHOP-7", "severity": "critical", "transition": "Cart.unavailable"}
PERIOD = {
    "from": "2026-03-01", "to": "2026-03-31", "partial": True,
    "files": [{"path": "backend/goods.java", "changes": 17}],
}
SECTIONS = {
    "inventory": {
        "source": "Analyst", "scope": "Cart", "revision": "a" * 40,
        "features": [
            {"id": "stock", "title": "Stock", "requirements": ["check_stock"]},
            {"id": "promo", "title": "Promotions", "gap": "Missing rule"},
        ],
    },
    "defects": {"source": "Tracker", "items": [DEFECT]},
    "churn": {
        "source": "History",
        "periods": [
            PERIOD,
            {"from": "2026-02-01", "to": "2026-02-28", "partial": False,
             "files": [{"path": "backend/goods.java", "changes": 0}]},
        ],
    },
    "freshness": {
        "source": "Review",
        "files": [{"path": "frontend/goods.ts", "reviewed": "2026-03-05", "changed": True}],
    },
}


def source(project, role="viewer", *, action="workspace", **query):
    return project.execute(action, {"id": "user"}, permissions(role), None, query, None)


class EvidenceTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.store = Store(temp.name)

    def demo(self, name="storefront"):
        with redirect_stdout(StringIO()):
            sample(self.store, name, name)
        project = local_project(self.store, name)
        project.repo.refresh()
        return project

    def test_operator_cli(self):
        # Reopening an existing installation must install the new table.
        project = self.demo()
        with self.store.db() as db:
            db.execute("DROP TABLE evidence")

        def cli(*args, raw=b""):
            return json.loads(subprocess.check_output(
                [sys.executable, "-m", "tools.evidence", "storefront", *args],
                cwd=ROOT, env=dict(os.environ, ATLAS_HOME=str(self.store.home)), input=raw,
            ))

        identity = cli("--identity")
        self.assertEqual(identity, {
            "project": "storefront", "revision": project.repo.branches()["main"], "layout": "",
        })
        doc = json.dumps(identity | SECTIONS).encode()
        self.assertEqual(cli(raw=doc), identity)
        restored = local_project(Store(self.store.home), "storefront")
        self.assertEqual(source(restored)["source"]["evidence"], SECTIONS)
        with self.store.db() as db:
            row = db.execute("SELECT user,project,branch,revision FROM audit WHERE action='evidence'").fetchone()
        self.assertEqual(tuple(row), ("operator", "storefront", "main", identity["revision"]))

    def test_replace_and_clear(self):
        project = self.demo()
        identity = snapshot_identity(project)
        import_evidence(project, identity | SECTIONS)
        empty = {"source": "Tracker", "items": []}
        import_evidence(project, identity | {"defects": empty})
        self.assertEqual(source(project)["source"]["evidence"], SECTIONS | {"defects": empty})
        import_evidence(project, identity | {"defects": None})
        expected = {key: value for key, value in SECTIONS.items() if key != "defects"}
        self.assertEqual(source(project)["source"]["evidence"], expected)

    def test_pipeline_without_git(self):
        self.store.account("user", "temporary-secret", "user@example.org")
        folder = ROOT / "examples/storefront"
        paths = json.loads((folder / "atlas.project.json").read_text())["layers"]
        layers = {
            k: {"source": "api", "repository": "shop", "paths": names} for k, names in paths.items()
        }
        config = {"id": "shop", "title": "Shop", "layers": layers}
        keys = {}

        def publish(layer, seq=1):
            pipeline.publish(project, layer, "Bearer " + keys[layer], {
                "repository": "shop", "branch": "main", "commit": f"{seq:040x}", "sequence": seq,
                "files": {p: (folder / p).read_text(encoding="utf-8") for p in paths[layer]},
            })

        with patch("subprocess.Popen", side_effect=AssertionError("Git must not run")):
            catalog.prepare(self.store, config, "user", True)
            project = local_project(self.store, "shop")
            with self.assertRaises(ValueError):
                snapshot_identity(project)
            for layer in layers:
                body = {"project": "shop", "layer": layer, "action": "issue", "version": project.version}
                keys[layer] = pipeline.issue(self.store, body, "user")["token"]
                publish(layer)
            identity = snapshot_identity(project)
            self.assertNotEqual(identity["revision"], f"{1:040x}")
            import_evidence(project, identity | SECTIONS)
            self.assertEqual(source(project)["source"]["evidence"], SECTIONS)
            publish("tests", 2)
            current = snapshot_identity(project)
            self.assertNotEqual(identity["revision"], current["revision"])
            self.assertEqual(source(project)["source"]["evidence"], {})
            self.assertEqual(source(project, revision=identity["revision"])["source"]["evidence"], SECTIONS)
            import_evidence(project, current | SECTIONS)
            layers["code"]["web"] = "https://git.example/shop"
            catalog.prepare(self.store, config | {"edit": True, "version": project.version}, "user", True)
            changed = local_project(self.store, "shop")
            self.assertNotEqual(changed.version, current["layout"])
            self.assertEqual(snapshot_identity(changed)["revision"], current["revision"])
            self.assertEqual(source(changed)["source"]["evidence"], {})
            with self.assertRaises(ValueError):
                import_evidence(project, current | {"churn": None})

    def test_seed_inventory(self):
        project = self.demo("atlas")
        versions = source(project, action="compare", leftBranch="atlas/demo/baseline")
        self.assertEqual(versions["left"]["source"]["evidence"], {})
        inventory = versions["right"]["source"]["evidence"]["inventory"]
        original = json.loads((ROOT / "docs/atlas-inventory.json").read_text(encoding="utf-8"))
        for feature in original["features"]:
            feature.pop("sources")
        self.assertEqual(inventory, original | {"source": "docs/atlas-inventory.json"})
        self.assertEqual(source(project, "guest")["source"]["evidence"], {"inventory": inventory})

    def test_wrong_scope(self):
        project = self.demo()
        identity = snapshot_identity(project)
        import_evidence(project, identity | SECTIONS)
        altered = identity | {"churn": None}
        for change in ({"project": "other"}, {"layout": "other"}, {"revision": "0" * 40}):
            with self.subTest(change=change), self.assertRaises(ValueError):
                import_evidence(project, altered | change)
        with self.assertRaises(ValueError):
            import_evidence(project, altered, "atlas/missing")
        self.assertEqual(source(project)["source"]["evidence"], SECTIONS)

    def test_invalid_evidence(self):
        project = self.demo()
        identity = snapshot_identity(project)
        import_evidence(project, identity | SECTIONS)
        for raw in (b'{"id":1,"id":2}', b"{}" + b" " * MAX_FILE, b"\xff", b"[]x"):
            with self.assertRaises(ValueError):
                read_json(raw)
        invalid = (
            {"debug": {}},
            {"defects": {"source": "x", "items": [DEFECT, DEFECT]}},
            {"defects": {"source": "x", "items": [DEFECT | {"severity": "urgent"}]}},
            {"defects": {"source": "x", "items": [DEFECT | {"transition": "Unknown.add"}]}},
            {"inventory": SECTIONS["inventory"] | {"features": []}},
            {"inventory": SECTIONS["inventory"] | {"features": [
                {"id": "x", "title": "x", "requirements": ["missing"]},
            ]}},
            {"inventory": SECTIONS["inventory"] | {"features": [
                {"id": "x", "title": "x", "gap": "x", "sources": ["hidden"]},
            ]}},
            {"freshness": {"source": "x", "files": [
                {"path": "frontend/goods.ts", "reviewed": "2026-02-29", "changed": True},
            ]}},
            *({"churn": {"source": "x", "periods": periods}} for periods in (
                [PERIOD, PERIOD], [PERIOD | {"partial": 1}], [PERIOD | {"to": "2025-01-01"}],
                [PERIOD | {"files": [{"path": "../secret.py", "changes": 1}]}],
                [PERIOD | {"files": [{"path": "backend/secret.java", "changes": 1}]}],
                [PERIOD | {"files": [{"path": "backend/goods.java", "changes": False}]}],
                [PERIOD | {"files": [{"path": "backend/goods.java", "changes": -1}]}],
            )),
        )
        for data in invalid:
            with self.subTest(data=data), self.assertRaises(ValueError):
                import_evidence(project, identity | {"freshness": None} | data)
        self.assertEqual(source(project)["source"]["evidence"], SECTIONS)
        with self.store.db() as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM audit WHERE action='evidence'").fetchone()[0], 1)

    def test_visibility(self):
        project = self.demo()
        import_evidence(project, snapshot_identity(project) | SECTIONS)
        for role in ("viewer", "guest", "read,none,read", "read,read,none"):
            expected = {"inventory": SECTIONS["inventory"]} if permissions(role)["code"] == "none" else SECTIONS
            comparison = source(project, role, action="compare")
            for version in (source(project, role), comparison["left"], comparison["right"]):
                with self.subTest(role=role):
                    self.assertEqual(version["source"]["evidence"], expected)
                    if permissions(role)["code"] == "none":
                        for secret in ("Tracker", "SHOP-7", "backend/goods.java", "frontend/goods.ts"):
                            self.assertNotIn(secret, json.dumps(version))
