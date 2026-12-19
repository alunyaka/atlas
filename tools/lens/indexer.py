"""Refresh the shared catalog independently of interactive searches.

One worker per long-lived Atlas process. A synchronous refresh is also useful
for short-lived callers, which never need to start a background thread.
"""
from collections import OrderedDict
from dataclasses import replace
import logging
import threading
from time import monotonic
from types import MethodType
import weakref

from . import projections
from .index_store import IndexStore, service_signature


LOG = logging.getLogger("atlas")


class CatalogIndexer:
    def __init__(self, state, service, *, interval=60):
        self.store = IndexStore(state)
        self.interval = interval
        self._condition = threading.Condition()
        self._queue = OrderedDict()
        self._active = set()
        self._closed = False
        self._thread = None
        # A thread holds its target until it exits. Do not retain App, its
        # sessions or its demo lease while waiting for the next update.
        if isinstance(service, MethodType):
            self._service = weakref.WeakMethod(service, self._stop)
        else:
            self._service = lambda: service

    def start(self):
        with self._condition:
            if self._closed or self._thread is not None:
                return
            self._thread = threading.Thread(target=self._run, name="atlas-catalog", daemon=True)
            self._thread.start()

    def _stop(self, _owner=None):
        # May run in the worker itself as the last App reference goes away.
        with self._condition:
            self._closed = True
            self._queue.clear()
            self._condition.notify_all()

    def close(self):
        self._stop()
        if self._thread and self._thread is not threading.current_thread():
            self._thread.join()

    def notify(self, pid):
        """Coalesce updates without moving an already queued project to the back."""
        with self._condition:
            if not self._closed:
                self._queue[pid] = None
                self._condition.notify_all()

    def _run(self):
        # Check the clock even when notifications keep arriving. Never hold the
        # queue lock during SQLite reads, Git operations or a project scan.
        deadline = monotonic()
        while True:
            with self._condition:
                if self._closed:
                    return
                remaining = deadline - monotonic()
                if remaining > 0:
                    if not self._queue:
                        self._condition.wait(remaining)
                        continue
                    pid, _ = self._queue.popitem(last=False)
            if remaining <= 0:
                try:
                    for pid in self.store.ids():
                        self.notify(pid)
                except Exception as exc:
                    if not self._closed:
                        LOG.warning("Catalog project list unavailable (%s)", type(exc).__name__)
                deadline = monotonic() + self.interval
            else:
                self.refresh(pid)

    def refresh(self, pid):
        """Serialize work for one project, including explicit synchronous requests."""
        with self._condition:
            self._condition.wait_for(lambda: self._closed or pid not in self._active)
            if self._closed:
                return
            self._active.add(pid)
            self._queue.pop(pid, None)
        signature = None
        try:
            signature = self.store.signature(pid)
            if signature:
                self._update(pid, signature)
        except Exception as exc:
            if self._closed:
                return
            # A failed remote must not stop other projects. Git/parse errors
            # may contain private paths or URLs, so never log their contents.
            LOG.warning("Catalog refresh failed for %s (%s)", pid, type(exc).__name__)
            if signature:
                try:
                    self.store.mark(pid, signature, "failed")
                except Exception as error:
                    LOG.warning("Catalog status unavailable for %s (%s)", pid, type(error).__name__)
        finally:
            with self._condition:
                self._active.remove(pid)
                self._condition.notify_all()

    def _head(self, project, signature):
        """Read the actual main heads, including independently published layers."""
        repo = project.repo
        repo.refresh()
        project.updated = monotonic()
        if self._closed:
            return None
        if project.spec and repo.api and repo.missing(repo.main_heads()):
            self.store.mark(project.id, signature, "waiting")
            return None
        branches, branch = repo.branches(), project.config["base"]
        revision = branches[branch]
        project.select(branches, branch, revision)
        return branches, branch, revision

    def _update(self, pid, signature):
        service = self._service()
        if service is None:
            return
        project = service(pid)
        del service
        with project.lock:
            # SQL may have changed twice while resolving the service. Compare
            # the actual source grants with the signature used for the write.
            if self._closed or project.invalid or service_signature(project) != signature:
                return
            head = self._head(project, signature)
            if not head or self._closed or not self.store.begin(pid, signature, head[2]):
                return
            captured = projections.capture(project, *head)

        # Captured paths and Git object IDs are immutable. Do not delay
        # interactive workspace requests while analyzing those objects.
        if self._closed:
            return
        workspace = self.store.state.home.resolve() / "catalog-cache" / signature
        documents = projections.build(replace(captured, workspace=workspace))
        with project.lock:
            if self._closed:
                return
            if project.invalid or self.store.signature(pid) != signature:
                self.notify(pid)
                return
            current = self._head(project, signature)
            if not current or self._closed:
                return
            if current[2] != head[2]:
                self.notify(pid)
                return
            self.store.finish(pid, signature, head[2], documents)
