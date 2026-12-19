"""Persistent catalog cache and application lifecycle, with real SQLite and Git."""
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import threading
import unittest
from unittest.mock import patch

from test_audit_api import register_helpdesk
from tools.admin import Store, permissions
from tools.company import App, create_app
from tools.lens.index_store import IndexStore


class IndexStoreTests(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.state = Store(Path(folder.name))
        self.store = IndexStore(self.state)
        self.projects = [dict(id="helpdesk", rights=permissions("viewer"))]

    def test_atomic_index(self):
        # Upgrade an existing volume without changing its registered projects.
        self.state.register("helpdesk", "/tmp/example.git", "model", "main")
        with self.state.db() as db:
            db.execute("DROP TABLE catalog_index")
        store = IndexStore(Store(self.state.home))
        pid = "helpdesk"
        sig = store.signature(pid)
        self.assertTrue(store.begin(pid, sig, "a" * 40))
        projections = {name: [dict(name=name)] for name in ("code", "tests", "both")}
        self.assertTrue(store.finish(pid, sig, "a" * 40, projections))
        self.assertFalse(store.begin(pid, sig, "a" * 40))
        self.assertTrue(store.begin(pid, sig, "b" * 40))
        with self.assertRaises(KeyError):
            store.finish(pid, sig, "b" * 40, {"code": []})
        for rights, mask in (("read,read,none", "code"), ("read,none,edit", "tests"), ("owner", "both")):
            item = store.read([dict(id=pid, rights=permissions(rights))])[pid]
            self.assertEqual((item["state"], item["docs"]), ("updating", projections[mask]))
        with self.state.db() as db:
            db.execute("UPDATE projects SET base='release' WHERE id=?", (pid,))
        self.assertFalse(store.finish(pid, sig, "b" * 40, projections))
        store.mark(pid, sig, "failed")
        self.assertEqual(store.read(self.projects)[pid], dict(state="building", updated=None, docs=[]))

    def test_startup(self):
        register_helpdesk(self.state)
        saved = threading.Event()
        finish = IndexStore.finish

        def record(store, *args):
            result = finish(store, *args)
            if result:
                saved.set()
            return result

        with patch.dict(os.environ, ATLAS_HOME=str(self.state.home), ATLAS_LOCAL_DEMO="0",
                        ATLAS_CATALOG_INTERVAL="300"), patch.object(IndexStore, "finish", record):
            app = create_app()
            try:
                self.assertEqual(app.index.interval, 300)
                self.assertTrue(saved.wait(15), "No index produced before the first request")
                item = self.store.read(self.projects)["helpdesk"]
                self.assertEqual(item["state"], "ready")
                self.assertEqual(item["docs"][0]["service"], "@helpdesk/code")
            finally:
                app.index.close()
        for value in ("0", "4", "86401", "30s"):
            with self.subTest(value=value), patch.dict(os.environ, ATLAS_CATALOG_INTERVAL=value):
                with self.assertRaisesRegex(ValueError, "ATLAS_CATALOG_INTERVAL"):
                    App(self.state)
