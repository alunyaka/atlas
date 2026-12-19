"""Durable, per-project search documents. Only the background worker writes them."""

from datetime import datetime, timezone
import json

from ..admin import digest
from . import catalog_sql
from .core import ANALYZER


def _fingerprint(project, spec, version, repos):
    # Bump the format tag for incompatible changes to the projection or its inputs.
    config = [project[k] for k in ("id", "title", "remote", "root", "base", "code", "tests")]
    sources = [[row[k] for k in ("id", "remote", "base", "enabled")] for row in repos]
    return digest(json.dumps(["catalog-index/2", ANALYZER, config, spec, version or "", sources],
                             sort_keys=True))


def service_signature(project):
    """Fingerprint the actual Project, which may predate an operator's change."""
    return _fingerprint(project.config, project.spec, project.version,
                        [project.connections[k] for k in sorted(project.connections)])


def signature(db, pid):
    """Match saved documents to today's source boundaries, independently of grants."""
    project = db.execute(
        """SELECT id, title, remote, root, base, code, tests, spec, version
           FROM projects LEFT JOIN layouts ON project=id WHERE id=?""", (pid,)
    ).fetchone()
    if project is None:
        return ""
    ids = {pid}
    spec = json.loads(project["spec"]) if project["spec"] else None
    if spec:
        layers = spec["layers"]
        ids = {layer["repository"] for layer in layers.values() if layer.get("source") != "api"}
    repos = []
    for rid in sorted(ids):
        row = db.execute("SELECT id, remote, base, enabled FROM repositories WHERE id=?", (rid,)).fetchone()
        if row is None:
            return ""
        repos.append(row)
    return _fingerprint(project, spec, project["version"], repos)


class IndexStore:
    def __init__(self, state):
        self.state = state

    def ids(self):
        with self.state.db() as db:
            return [r[0] for r in db.execute("SELECT id FROM projects ORDER BY id")]

    def signature(self, pid):
        with self.state.db() as db:
            db.execute("BEGIN")
            return signature(db, pid)

    def read(self, projects, *, options=None, kind="services"):
        """One coherent snapshot. Only diagnostic reads need entire documents."""
        results = {}
        with self.state.db() as db:
            db.execute("BEGIN")
            for project in projects:
                pid, rights = project["id"], project["rights"]
                code = rights.get("code") in ("read", "edit")
                tests = rights.get("tests") in ("read", "edit")
                if not (code or tests):
                    continue
                column = "both" if code and tests else "code" if code else "tests"
                fields = "state,updated" if options is not None else f"state,updated,{column}"
                row = db.execute(
                    f"SELECT {fields} FROM catalog_index WHERE project=? AND signature=?",
                    (pid, signature(db, pid)),
                ).fetchone()
                if not row:
                    results[pid] = dict(state="building", updated=None, docs=[])
                    continue
                if options is None:
                    docs = json.loads(row[column])
                else:
                    docs = catalog_sql.select_documents(db, pid, column, options, kind)
                results[pid] = dict(state=row["state"], updated=row["updated"], docs=docs)
        return results

    def changed(self, pid, revision):
        """Mark a known change before an open catalog receives its head event."""
        with self.state.db() as db:
            db.execute(
                """UPDATE catalog_index SET state='updating'
                   WHERE project=? AND revision<>? AND state IN ('ready','failed')""",
                (pid, revision),
            )

    def begin(self, pid, expected, revision):
        """Keep a previous result only while its configured sources are still valid."""
        with self.state.db() as db:
            db.execute("BEGIN IMMEDIATE")
            if not expected or signature(db, pid) != expected:
                return False
            row = db.execute("SELECT signature, revision, state FROM catalog_index WHERE project=?", (pid,)).fetchone()
            if row and row["signature"] == expected and row["revision"] is not None:
                same = revision == row["revision"]
                status = "ready" if same else "updating"
                if status != row["state"]:
                    db.execute("UPDATE catalog_index SET state=? WHERE project=?", (status, pid))
                return not same
            db.execute("INSERT OR REPLACE INTO catalog_index(project,signature,state) VALUES(?,?,'building')",
                       (pid, expected))
            return True

    def finish(self, pid, expected, revision, projections):
        documents = [json.dumps(projections[k], ensure_ascii=False, separators=(",", ":"), allow_nan=False)
                     for k in ("code", "tests", "both")]
        rows = catalog_sql.prepare(projections)
        with self.state.db() as db:
            db.execute("BEGIN IMMEDIATE")
            if not expected or signature(db, pid) != expected:
                return False
            updated = datetime.now(timezone.utc).isoformat(timespec="seconds")
            saved = db.execute(
                """UPDATE catalog_index SET state='ready', revision=?, updated=?, code=?, tests=?, both=?
                   WHERE project=? AND signature=? AND state IN ('building','updating')""",
                (revision, updated, *documents, pid, expected),
            ).rowcount
            if saved:
                catalog_sql.replace(db, pid, rows)
            return bool(saved)

    def mark(self, pid, expected, state):
        if state not in ("waiting", "failed"):
            raise ValueError("Invalid catalog index state")
        with self.state.db() as db:
            db.execute("BEGIN IMMEDIATE")
            if not expected or signature(db, pid) != expected:
                return
            if state == "failed" and db.execute(
                "UPDATE catalog_index SET state='failed' WHERE project=? AND signature=?", (pid, expected)
            ).rowcount:
                return
            db.execute("INSERT OR REPLACE INTO catalog_index(project,signature,state) VALUES(?,?,?)",
                       (pid, expected, state))
