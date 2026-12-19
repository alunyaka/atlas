"""Scheduling, revision races and shutdown of the in-process catalog worker."""

import gc
from pathlib import Path
from tempfile import TemporaryDirectory
import threading
import unittest
from unittest.mock import patch
import weakref

from test_audit_api import git, register_helpdesk
from tools.admin import Store, permissions
from tools.company import App
from tools.lens import projections


class CatalogIndexerTests(unittest.TestCase):
    def setUp(self):
        root = TemporaryDirectory(prefix="Atlas catalog ")
        self.addCleanup(root.cleanup)
        self.state = Store(Path(root.name) / "data")
        self.app = App(self.state)
        self.index = self.app.index
        self.addCleanup(self.index.close)

    def row(self, pid="helpdesk"):
        return self.index.store.read([dict(id=pid, rights=permissions("viewer"))])[pid]

    def test_head_changed(self):
        register_helpdesk(self.state)
        service = self.app.service("helpdesk")
        work = self.state.home / "checkout"
        origin = self.state.home / "helpdesk.git"
        old = git(origin, "rev-parse", "main")
        build, finish = projections.build, self.index.store.finish
        done = threading.Event()
        attempted, installed = [], []

        def move(captured):
            attempted.append(captured.revision)
            if captured.revision == old:
                # Git advances without an Atlas request or a notification.
                if not service.lock.acquire(blocking=False):
                    raise AssertionError("Project.lock held during scan")
                service.lock.release()
                git(work, "checkout", "-q", "main")
                git(work, "commit", "-qm", "Second revision", "--allow-empty")
                git(work, "push", "-q", str(origin), "main")
            return build(captured)

        def save(pid, signature, revision, documents):
            result = finish(pid, signature, revision, documents)
            installed.append(revision)
            done.set()
            return result

        with patch.object(projections, "build", move), patch.object(self.index.store, "finish", save):
            self.index.start()
            self.assertTrue(done.wait(10))
            self.index.close()
        new = git(origin, "rev-parse", "main")
        self.assertNotEqual(old, new)
        self.assertEqual(attempted, [old, new])
        self.assertEqual(installed, [new])
        self.assertEqual(self.row()["docs"][0]["revision"], new)

    def test_configuration_changed(self):
        register_helpdesk(self.state)
        build = projections.build

        def narrow(captured):
            with self.app.updating("helpdesk"), self.state.db() as db:
                db.execute("UPDATE projects SET code='' WHERE id='helpdesk'")
            return build(captured)

        with patch.object(projections, "build", narrow), patch.object(self.index.store, "finish") as save:
            self.index.refresh("helpdesk")
            save.assert_not_called()
        self.assertEqual(self.row(), {"state": "building", "updated": None, "docs": []})
        self.index.refresh("helpdesk")
        entry = self.row()
        self.assertEqual(entry["state"], "ready")
        self.assertEqual([doc["layer"] for doc in entry["docs"]], ["tests"])

    def test_serial_refresh(self):
        register_helpdesk(self.state)
        started, second, release = (threading.Event() for _ in range(3))
        build = projections.build

        def pause(captured):
            started.set()
            if not release.wait(5):
                raise TimeoutError
            return build(captured)

        def duplicate():
            second.set()
            self.index.refresh("helpdesk")

        with patch.object(projections, "build", side_effect=pause) as collect:
            first = threading.Thread(target=self.index.refresh, args=("helpdesk",))
            other = threading.Thread(target=duplicate)
            first.start()
            try:
                self.assertTrue(started.wait(5))
                other.start()
                self.assertTrue(second.wait(5))
            finally:
                release.set()
                first.join(10)
                if other.ident is not None:
                    other.join(10)
            self.assertFalse(first.is_alive() or other.is_alive())
            self.assertEqual(self.row()["state"], "ready")
            self.assertEqual(collect.call_count, 1)

    def test_retry(self):
        register_helpdesk(self.state)
        self.state.register("other", str(self.state.home / "helpdesk.git"), "atlas", "main", code="helpdesk")
        self.index.interval = 0.1
        done = threading.Event()
        store = self.index.store
        build, finish, ids = projections.build, store.finish, store.ids
        visits = []

        def recover(captured):
            visits.append(captured.project)
            if len(visits) == 1:
                raise ValueError("private source detail")
            return build(captured)

        def save(pid, *args):
            result = finish(pid, *args)
            if pid == "helpdesk":
                done.set()
            return result

        attempts = 0

        def discover():
            nonlocal attempts
            attempts += 1
            if attempts == 1:
                raise OSError("private configuration")
            return ids()

        with self.assertLogs("atlas", level="WARNING") as logs, patch.object(store, "ids", discover), \
                patch.object(projections, "build", recover), patch.object(store, "finish", save):
            self.index.start()
            self.assertTrue(done.wait(10))
            self.index.close()
        self.assertNotIn("private", str(logs.output))
        self.assertEqual(visits, ["helpdesk", "other", "helpdesk"])
        for pid in ("helpdesk", "other"):
            self.assertEqual(self.row(pid)["state"], "ready")

    def test_fair_queue(self):
        # A stream of notifications for one project cannot suppress the timer
        # or move a different project's work behind the same repeated request.
        index, visits = self.index, []
        done = threading.Event()
        clock = 0

        def update(pid):
            nonlocal clock
            visits.append(pid)
            if pid == "cold" or len(visits) > 4:
                index.close()
                done.set()
                return
            for _ in range(100):
                index.notify("hot")
            clock += index.interval

        with patch("tools.lens.indexer.monotonic", lambda: clock), patch.object(index, "refresh", update), \
                patch.object(index.store, "ids", lambda: ["hot", "cold"] if visits else ["hot"]):
            index.start()
            first = index._thread
            index.start()
            self.assertTrue(done.wait(5))
            index.close()
        self.assertIs(index._thread, first)
        self.assertEqual(visits, ["hot", "hot", "cold"])
        self.assertFalse(first.is_alive())

    def test_lifetime(self):
        self.assertIsNone(self.index._thread)
        self.index.notify("project")
        self.assertIsNone(self.index._thread)
        app = App(self.state)
        index = app.index
        self.addCleanup(index.close)
        ready = threading.Event()

        def no_projects():
            ready.set()
            return []

        with patch.object(index.store, "ids", no_projects):
            index.start()
            self.assertTrue(ready.wait(5))
            owner = weakref.ref(app)
            del app
            gc.collect()
            index._thread.join(5)
        self.assertIsNone(owner())
        self.assertFalse(index._thread.is_alive())

    def test_shutdown(self):
        register_helpdesk(self.state)
        busy, release = threading.Event(), threading.Event()
        capture = projections.capture

        def pause(*args):
            paths = capture(*args)
            busy.set()
            if not release.wait(5):
                raise TimeoutError
            return paths

        with patch.object(projections, "capture", pause), patch.object(projections, "build") as build, \
                patch.object(self.index.store, "finish") as save:
            self.index.start()
            try:
                self.assertTrue(busy.wait(5))
                owner = weakref.ref(self.app)
                del self.app
                gc.collect()
                self.assertIsNone(owner())
            finally:
                release.set()
            self.index._thread.join(5)
            self.assertFalse(self.index._thread.is_alive())
            build.assert_not_called()
            save.assert_not_called()
