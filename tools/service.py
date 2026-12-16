"""Git snapshots, layer policy and optimistic editing for Atlas."""

import json
import re
import secrets
import threading
import time
from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory

from .atlas import AtlasError, load, safe_path
from .repo import Conflict, MANIFEST, MAX_FILE, MAX_PROJECT, Repo

SHA = re.compile("[0-9a-f]{40}")


class Problem(ValueError):
    def __init__(self, status, message):
        super().__init__(message)
        self.status = status


def require(condition, message="Действие недоступно", status=403):
    if not condition:
        raise Problem(status, message)


def parse_files(files):
    """Materialize only validated DSL paths. No checkout or execution of project code."""
    if MANIFEST not in files or sum(len(s.encode()) for s in files.values()) > MAX_PROJECT:
        raise Problem(422, "Нет манифеста или проект больше 4 МиБ")
    with TemporaryDirectory() as temp:
        for name, text in files.items():
            require(
                safe_path(name)
                and (name.endswith(".atlas") or name == MANIFEST)
                and len(text.encode()) <= MAX_FILE,
                "Недопустимый файл или размер больше 1 МиБ",
                422,
            )
            path = Path(temp, name)
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8")
        try:
            model = load(temp)
        except AtlasError as exc:
            raise Problem(422, str(exc).replace(temp + "/", "")) from None
    return model, json.loads(files[MANIFEST])


def redact(model, access):
    result = dict(model)
    if access["code"] == "none":
        result["implements"] = {}
    if access["tests"] == "none":
        result["tests"] = {}
    return result


def sources(project, model):
    """Only explicit bindings inside directories approved by the operator are readable."""
    paths = {}
    for layer, key, field in (("code", "implements", "source"), ("tests", "tests", "target")):
        prefixes = tuple(d + "/" for d in project[layer].split(",") if d)
        for ref, binding in model[key].items():
            name = (binding.get(field) or "").split("::", 1)[0]
            if safe_path(name) and name.startswith(prefixes):
                paths[f"{layer}:{ref}"] = name
    return paths


def compare(before, after):
    """Small semantic diff. A changed ordered path counts as a changed scenario."""
    changes = []
    for group in ("requirements", "modules", "scenarios", "implements", "tests", "triggers"):
        for key in sorted(before[group].keys() | after[group].keys()):
            a, b = before[group].get(key), after[group].get(key)
            if a != b:
                operation = "added" if a is None else "removed" if b is None else "changed"
                changes.append({"kind": group, "id": key, "op": operation, "before": a, "after": b})
    if before["product"] != after["product"]:
        changes.append(
            {
                "kind": "product",
                "id": after["product"]["id"],
                "op": "changed",
                "before": before["product"],
                "after": after["product"],
            }
        )
    return changes


def check_run(doc, model):
    """Accept only known test IDs. A green report requires the whole trace in order."""

    def check(value):
        require(value, "Отчёт не соответствует модели или формату Atlas", 422)

    env, created, results = (doc.get(k) for k in ("environment", "created", "results"))
    check(isinstance(env, str) and 0 < len(env) <= 120 and env.isprintable())
    check(isinstance(created, str) and len(created) <= 48)
    try:
        check(datetime.fromisoformat(created.replace("Z", "+00:00")).tzinfo is not None)
    except ValueError:
        check(False)
    check(isinstance(results, list) and 0 < len(results) <= len(model["tests"]))
    rows = {}
    for row in results:
        check(isinstance(row, dict))
        name, status, steps, checks = (row.get(k) for k in ("test", "status", "steps", "checks"))
        check(isinstance(name, str) and name in model["tests"] and name not in rows)
        binding = model["tests"][name]
        expect = [s["id"] for s in model["scenarios"][binding["scenario"]]["steps"]]
        check(status in ("passed", "failed", "skipped", "incomplete"))
        check(
            isinstance(steps, list)
            and isinstance(checks, list)
            and all(isinstance(s, str) for s in steps + checks)
        )
        check(
            expect[: len(steps)] == steps
            and len(set(checks)) == len(checks)
            and set(checks) <= set(binding["covers"])
        )
        if status == "passed":
            check(steps == expect and set(checks) == set(binding["covers"]))
        rows[name] = {"test": name, "status": status, "steps": steps, "checks": checks}
    return {
        "revision": doc["revision"],
        "created": created,
        "environment": env,
        "results": list(rows.values()),
    }


class Project:
    """One serialized writer per project. Run one multi-threaded server process."""

    def __init__(self, state, config):
        self.state = state
        self.config = config
        self.id = config["id"]
        self.lock = threading.Lock()
        self.repo = Repo(state.home / "cache" / self.id, config["remote"], config["root"], config["base"])
        self.updated = 0

    def snapshot(self, revision, trusted, access, files=None):
        if files is None:
            files = self.repo.files(revision)
        try:
            model, manifest = parse_files(files)
        except Problem as exc:
            if "none" in access.values():
                visible = [
                    p for k, paths in trusted["layers"].items() if access[k] != "none" for p in paths
                ]
                if revision is not None or not any(str(exc).startswith(p + ":") for p in visible):
                    raise Problem(
                        422, "Модель не проходит проверку. Попросите владельца проверить все слои."
                    ) from None
            raise
        require(manifest == trusted, "Состав файлов отличается от основной ветки. Проверьте манифест.", 409)
        return redact(model, access)

    def draft(self, user, branch, names, payload=None):
        with self.state.db() as db:
            args = (user, self.id, branch)
            if payload is not None:
                db.execute("DELETE FROM drafts WHERE user=? AND project=? AND branch=?", args)
                if payload["changes"]:
                    db.execute(
                        "INSERT INTO drafts VALUES(?,?,?,?)",
                        (*args, json.dumps(payload, ensure_ascii=False)),
                    )
                return
            row = db.execute(
                "SELECT payload FROM drafts WHERE user=? AND project=? AND branch=?", args
            ).fetchone()
        if row:
            saved = json.loads(row[0])
            return {
                k: ({f: v for f, v in obj.items() if f in names} if isinstance(obj, dict) else obj)
                for k, obj in saved.items()
            }

    def report(self, revision):
        with self.state.db() as db:
            row = db.execute(
                "SELECT payload FROM runs WHERE project=? AND revision=? ORDER BY id DESC LIMIT 1",
                (self.id, revision),
            ).fetchone()
        return json.loads(row[0]) if row else None

    def execute(self, action, actor, access, branch, query, payload):
        with self.lock:
            if (
                time.monotonic() - self.updated >= 5
                or action in ("commit", "create", "run")
                or not self.updated
            ):
                self.repo.refresh()
                self.updated = time.monotonic()
            return self._action(action, actor, access, branch, query, payload)

    def _action(self, action, actor, access, branch, query, body):
        repo, user = self.repo, actor["id"]
        base = self.config["base"]
        branches = repo.branches()
        require(base in branches, "Основная ветка не найдена", 404)
        branch = branch or base
        require(
            branch in branches and (branch == base or branch.startswith("atlas/")), "Ветка недоступна", 404
        )
        head = branches[branch]
        if action == "head":
            return {"revision": head, "run": self.run_id(head) if access["tests"] != "none" else 0}
        revision = query.get("revision") or head
        if action == "run":
            revision = body.get("revision")
        require(isinstance(revision, str) and SHA.fullmatch(revision), "Нужен SHA ревизии", 422)
        require(revision == head or repo.is_ancestor(revision, branch), "Версия не принадлежит ветке", 404)
        if action == "history":
            history = repo.history(branch, 60)
            if "none" in access.values():
                for h in history:
                    h["subject"] = "Изменения в репозитории"
            return {"commits": history}

        trusted_files = repo.files(branches[base])
        try:
            _, trusted = parse_files(trusted_files)
        except Problem:
            if "none" in access.values():
                raise Problem(422, "Основная модель некорректна. Обратитесь к владельцу.") from None
            raise
        files = trusted_files if revision == branches[base] else repo.files(revision)
        layers = {
            name: k for k, paths in trusted["layers"].items() for name in paths if access[k] == "edit"
        }
        writable = (
            branch != base
            and branch.startswith("atlas/")
            and revision == head
            and not query.get("revision")
            and bool(layers)
        )

        if action in ("files", "draft", "validate", "commit"):
            require(writable)
            require(files.get(MANIFEST) == trusted_files[MANIFEST], "Манифест рабочей ветки изменён", 409)
            require(layers.keys() <= files.keys(), "Файлы удалены в Git", 409)
            if action == "files":
                return {
                    "revision": head,
                    "files": {f: files[f] for f in layers},
                    "layers": layers,
                    "draft": self.draft(user, branch, layers),
                }
            changes = body.get("changes")
            expected = body.get("revision")
            require(
                isinstance(changes, dict)
                and changes.keys() <= layers.keys()
                and all(isinstance(s, str) and len(s.encode()) <= MAX_FILE for s in changes.values()),
                "Недопустимое изменение файла",
                403,
            )
            if action == "draft":
                original = body.get("base", {})
                require(
                    isinstance(expected, str)
                    and SHA.fullmatch(expected)
                    and isinstance(original, dict)
                    and original.keys() <= layers.keys()
                    and all(isinstance(s, str) for s in original.values()),
                    "Неверный формат черновика",
                    422,
                )
                self.draft(
                    user, branch, layers, {"changes": changes, "base": original, "revision": expected}
                )
                return {"revision": head}
            if expected != head:
                raise Conflict("Ветка изменилась. Сопоставьте новую версию с черновиком.")
            next_model = self.snapshot(None, trusted, access, files | changes)
            if action == "validate":
                return {"model": next_model}
            sha = repo.commit(branch, head, changes, body.get("message"), user, actor["email"])
            self.draft(user, branch, layers, {"changes": {}})
            self.state.audit(user, action, self.id, branch, sha)
            return {"revision": sha}

        model = self.snapshot(revision, trusted, access, files)
        if action == "run":
            payload = json.dumps(check_run(body, model), ensure_ascii=False)
            with self.state.db() as db:
                db.execute(
                    "INSERT INTO runs(project,revision,payload) VALUES(?,?,?)", (self.id, revision, payload)
                )
            self.state.audit("CI", "report", self.id, branch, revision)
            return {"revision": revision}
        if action == "create":
            require(bool(layers) and revision == head and not query.get("revision"))
            if body.get("revision") != head:
                raise Conflict("Обновите страницу. Ветка уже изменилась.")
            work = "atlas/" + user + "/" + secrets.token_hex(5)
            repo.create(work, revision)
            self.state.audit(user, action, self.id, work, revision)
            return {"branch": work, "revision": revision}
        if action == "diff":
            other = query.get("from", branches[base])
            require(SHA.fullmatch(other) and (other == branches[base] or repo.is_ancestor(other, branch)))
            return {
                "changes": compare(self.snapshot(other, trusted, access), model),
                "from": other,
                "to": revision,
            }
        paths = sources(self.config, model)
        if action == "file":
            path = paths.get(query.get("ref"))
            require(path)
            return {"path": path, "text": repo.source(revision, path)}
        require(action == "workspace", "Неизвестный запрос", 404)
        runs = access["tests"] != "none"
        info = {
            "revision": revision,
            "head": head,
            "branch": branch,
            "base": base,
            "project": self.id,
            "user": user,
            "access": access,
            "writable": writable,
            "sources": paths,
            "run": self.run_id(revision) if runs else 0,
            "report": self.report(revision) if runs else None,
            "branches": [base] + [k for k in branches if k != base and k.startswith("atlas/")],
        }
        return {"source": info, "model": model}

    def run_id(self, sha):
        with self.state.db() as db:
            return db.execute(
                "SELECT coalesce(max(id),0) FROM runs WHERE project=? AND revision=?", (self.id, sha)
            ).fetchone()[0]
