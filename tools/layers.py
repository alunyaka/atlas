"""Assemble the registered Atlas files without checking out application code."""

import hashlib
import json
import time
from datetime import datetime, timezone

from .repo import Repo, RepoError, MANIFEST, MAX_PROJECT, Conflict


class LayerReadError(RepoError):
    """Detailed diagnostic for an administrator or a reader of all layers."""


class LayerRepo:
    def __init__(self, state, project, spec, repositories, version, cache=None):
        self.state, self.project, self.spec, self.version = state, project, spec, version
        self.base = repositories[spec["layers"]["analysis"]["repository"]]["base"]
        self.repos = {}
        self.files_by_layer = {}
        self.locations = {}
        self.multi = len(repositories) > 1
        self.refs = {}
        for rid, cfg in repositories.items():
            cache_dir = (cache or state.home / "layers" / project) / rid
            self.repos[rid] = Repo(cache_dir, cfg["remote"], "", cfg["base"])
        for layer, part in spec["layers"].items():
            rid = part["repository"]
            names = []
            for path in part["paths"]:
                name = rid + "/" + path if self.multi else path
                if name in self.locations:
                    raise RepoError(f"Файл {name} назначен дважды")
                self.locations[name] = (rid, path, layer)
                names.append(name)
            self.files_by_layer[layer] = names

    def manifest(self):
        return json.dumps(
            {"format": "atlas-project/1", "product": self.spec["product"], "layers": self.files_by_layer},
            ensure_ascii=False,
        )

    def refresh(self):
        for repo in self.repos.values():
            repo.refresh()
        self.reload()

    def reload(self):
        self.refs = {rid: r.branches() for rid, r in self.repos.items()}
        for rid, repo in self.repos.items():
            if repo.base not in self.refs[rid]:
                raise LayerReadError(f"{rid} — основная ветка не найдена")

    def main_heads(self):
        return {rid: self.refs[rid][r.base] for rid, r in self.repos.items()}

    def heads_for(self, branch):
        if branch == self.base:
            return self.main_heads()
        return {rid: self.refs[rid].get(branch, self.refs[rid][r.base]) for rid, r in self.repos.items()}

    def branches(self):
        branches = {self.base}
        for refs in self.refs.values():
            branches.update(b for b in refs if b.startswith("atlas/"))
        if not self.multi:
            return {b: next(iter(self.refs.values()))[b] for b in sorted(branches)}
        return {b: self.ref(self.heads_for(b)) for b in sorted(branches)}

    @staticmethod
    def ref(heads):
        if len(heads) == 1:
            return next(iter(heads.values()))
        return hashlib.sha256(json.dumps(heads, sort_keys=True).encode()).hexdigest()[:40]

    def observe(self, branch):
        if not self.multi:
            return
        heads = self.heads_for(branch)
        with self.state.db() as db:
            db.execute(
                "INSERT OR IGNORE INTO snapshots VALUES(?,?,?,?,?,?)",
                (self.project, self.version, branch, self.ref(heads), json.dumps(heads), time.time_ns()),
            )

    def resolve(self, revision, branch=None):
        if not self.multi:
            return {next(iter(self.repos)): revision}
        with self.state.db() as db:
            row = db.execute(
                """SELECT heads FROM snapshots WHERE project=? AND version=? AND ref=?
                AND (? IS NULL OR branch=?)""",
                (self.project, self.version, revision, branch, branch),
            ).fetchone()
        if not row:
            raise RepoError("Снимок проекта недоступен")
        return json.loads(row[0])

    def is_ancestor(self, revision, branch):
        try:
            heads = self.resolve(revision, branch)
        except RepoError:
            return False
        for rid, sha in heads.items():
            repo = self.repos[rid]
            if not repo.is_ancestor(sha, branch if branch in self.refs[rid] else repo.base):
                return False
        return True

    def history(self, branch, limit):
        if not self.multi:
            return next(iter(self.repos.values())).history(branch, limit)
        with self.state.db() as db:
            rows = db.execute(
                """SELECT * FROM snapshots WHERE project=? AND version=? AND branch=?
              ORDER BY created DESC LIMIT ?""",
                (self.project, self.version, branch, limit),
            ).fetchall()
        return [
            dict(
                sha=r["ref"],
                author="Atlas",
                subject="Снимок · " + " · ".join(f"{k} {v[:8]}" for k, v in json.loads(r["heads"]).items()),
                date=datetime.fromtimestamp(r["created"] / 1e9, timezone.utc).isoformat(),
            )
            for r in rows
        ]

    def read_layers(self, heads):
        files = {}
        total = 0
        for name, (rid, path, layer) in self.locations.items():
            repo = self.repos[rid]
            try:
                entry = repo.selected(heads[rid], [path])[path]
                total += entry[2]
                if total > MAX_PROJECT:
                    raise RepoError("Модель больше 4 МиБ")
                files[name] = repo._read(entry)
            except RepoError as exc:
                raise LayerReadError(f"{layer} — {rid}/{path} · {exc}") from None
        return files

    def files(self, revision):
        return self.read_layers(self.resolve(revision)) | {MANIFEST: self.manifest()}

    def source(self, revision, path, layer):
        rid = self.spec["layers"][layer]["repository"]
        return self.repos[rid].source(self.resolve(revision)[rid], path)

    def create(self, branch, revision, access):
        # Create in the first writable repository only. Each other repo creates
        # its matching branch with its own first commit, never a partial multi-push.
        rid = next(part["repository"] for k, part in self.spec["layers"].items() if access[k] == "edit")
        self.repos[rid].create(branch, self.resolve(revision)[rid])
        self.reload()
        self.observe(branch)

    def commit(self, branch, expected, changes, message, author, email):
        if not changes:
            raise RepoError("Нет изменений для коммита")
        if self.branches().get(branch) != expected:
            raise Conflict("Ветка изменилась")
        destinations = {self.locations[k][0] for k in changes}
        if len(destinations) != 1:
            raise RepoError("Изменения разных репозиториев надо фиксировать по отдельности.")
        rid = destinations.pop()
        repo = self.repos[rid]
        paths = {self.locations[k][1]: v for k, v in changes.items()}
        repo.commit(
            branch,
            self.resolve(expected)[rid],
            paths,
            message,
            author,
            email,
            selected=paths,
            create=branch not in self.refs[rid],
        )
        self.reload()
        self.observe(branch)
        return self.branches()[branch]
