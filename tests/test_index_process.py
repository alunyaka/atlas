"""The catalog worker consumes immutable, layer-scoped snapshots in isolation."""
from dataclasses import replace
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from test_audit_api import git, register_helpdesk
from tools.admin import Store, permissions
from tools.company import App
from tools.lens import process_worker, projections


class ProcessTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.state = Store(Path(temp.name))
        register_helpdesk(self.state)
        self.app = App(self.state)
        self.addCleanup(self.app.index.close)
        self.project = self.app.service("helpdesk")
        self.work = self.state.home / "checkout"
        git(self.work, "checkout", "-q", "main")

    def snapshot(self):
        with self.project.lock:
            self.project.repo.refresh()
            branches = self.project.repo.branches()
            self.project.select(branches, "main", branches["main"])
            result = projections.capture(self.project, branches, "main", branches["main"])
            return replace(result, workspace=self.state.home / "analysis")

    def advance(self):
        git(self.work, "commit", "-qam", "Next", "--allow-empty")
        git(self.work, "push", "-q", str(self.state.home / "helpdesk.git"), "main")

    def test_isolated_reuse(self):
        first = self.snapshot()
        cold = process_worker.invoke(first)
        self.assertNotEqual(cold["stats"]["pid"], os.getpid())
        self.assertFalse(cold["stats"]["reused"])
        self.assertEqual(cold["documents"], projections.project_documents(first))
        self.advance()
        new = self.snapshot()
        self.assertNotEqual(first.revision, new.revision)
        warm = process_worker.invoke(new)
        self.assertTrue(warm["stats"]["reused"])
        self.assertEqual(warm["documents"], projections.project_documents(new))
        source, = new.sources
        only = replace(source, scope=frozenset(x for x in source.scope if x[0] == "tests"))
        restricted = process_worker.invoke(replace(new, sources=(only,)))
        self.assertFalse(restricted["stats"]["reused"])
        self.assertEqual(restricted["documents"]["code"], [])

    def test_change_and_corruption(self):
        before = process_worker.invoke(self.snapshot())
        (self.work / "helpdesk/intake.py").write_text("def add_ticket(): pass\n")
        self.advance()
        new = self.snapshot()
        after = process_worker.invoke(new)
        self.assertFalse(after["stats"]["reused"])
        self.assertNotEqual(before["documents"], after["documents"])
        self.assertEqual(after["documents"], projections.project_documents(new))
        (new.workspace / "latest.json").write_text("{")
        restored = process_worker.invoke(new)
        self.assertFalse(restored["stats"]["reused"])
        self.assertEqual(restored["documents"], after["documents"])

    def test_timeout_keeps_previous_revision(self):
        index = self.app.index
        actor = dict(id="helpdesk", rights=permissions("viewer"))
        index.refresh("helpdesk")
        before = index.store.read([actor])["helpdesk"]
        self.assertEqual(before["state"], "ready")
        self.advance()
        with patch.object(process_worker, "invoke", side_effect=subprocess.TimeoutExpired("scan", 600)), \
                self.assertLogs("atlas", level="WARNING"):
            index.refresh("helpdesk")
        failed = index.store.read([actor])["helpdesk"]
        self.assertEqual(failed["state"], "failed")
        self.assertEqual(failed["docs"], before["docs"])
        index.refresh("helpdesk")
        self.assertEqual(index.store.read([actor])["helpdesk"]["state"], "ready")
