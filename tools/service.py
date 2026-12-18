"""Git snapshots, layer policy and optimistic editing for Atlas."""

import json
import re
import secrets
import threading
import time
from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory

from .links import permalink
from .layers import LayerReadError, LayerRepo
from .atlas import AtlasError, TARGETS, equal_value, load, safe_path
from .repo import Conflict, MANIFEST, MAX_FILE, MAX_PROJECT, Repo

SHA = re.compile("[0-9a-f]{40}")


class Problem(ValueError):
    def __init__(self, status, message):
        super().__init__(message)
        self.status = status


def require(condition, message="Действие недоступно", status=403):
    if not condition:
        raise Problem(status, message)


def parse_files(files, unassigned=False, *, assignments=None):
    """Materialize only validated DSL paths. No checkout or execution of project code."""
    if (not unassigned and MANIFEST not in files) or sum(
        len(s.encode()) for s in files.values()
    ) > MAX_PROJECT:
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
            try:
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(text, encoding="utf-8")
            except (FileExistsError, IsADirectoryError, NotADirectoryError):
                raise Problem(422, "Проверьте пути. Один из файлов указан как каталог.") from None
        try:
            model = load(temp, assignments=assignments)
        except AtlasError as exc:
            raise Problem(422, str(exc).replace(temp + "/", "")) from None
    return model, None if unassigned else json.loads(files[MANIFEST])


def layer_access(access, layers):
    """An extension inherits the role of its base, before applying transport restrictions."""
    return {**access, **{k: access[k.partition(".")[0]] for k in layers if "." in k}}


def redact(model, access):
    result = dict(model)
    if access["code"] == "none":
        result["implements"] = {}
        result["artifacts"] = {}
    if access["tests"] == "none":
        result["tests"] = {}
    # An analysis object may contain metadata supplied by a restricted layer.
    for kind in TARGETS:
        table = kind + "s"
        for name, obj in result.get(table, {}).items():
            if "extensions" not in obj:
                continue
            visible = []
            for extension in obj["extensions"]:
                layer = extension["layer"]
                if access.get(layer, access[layer.partition(".")[0]]) != "none":
                    visible.append(extension)
            if len(visible) != len(obj["extensions"]):
                if result[table] is model[table]:
                    result[table] = dict(model[table])
                filtered = dict(obj)
                if visible:
                    filtered["extensions"] = visible
                else:
                    del filtered["extensions"]
                result[table][name] = filtered
    return result


def source_allowed(name, prefixes):
    return (
        safe_path(name)
        and name.startswith(prefixes)
        and len(name.encode()) <= 1024
        and name.split("/")[-1] != MANIFEST
        and not name.endswith(".atlas")
    )


def sources(project, model):
    """Only explicit bindings inside directories approved by the operator are readable."""
    paths = {}
    for layer, key, field in (("code", "implements", "source"), ("tests", "tests", "target")):
        prefixes = tuple(d + "/" for d in project[layer].split(",") if d)
        for ref, binding in model[key].items():
            name = (binding.get(field) or "").split("::", 1)[0]
            if source_allowed(name, prefixes):
                paths[f"{layer}:{ref}"] = name
    return paths


def compare(before, after):
    """Report layout independently of components, including snapshots without placement data."""
    changes = []
    for group in ("requirements", "modules", "scenarios", "implements", "tests", "triggers",
                  "components", "connections", "placements", "artifacts"):
        left, right = before.get(group, {}), after.get(group, {})
        for key in sorted(left.keys() | right.keys()):
            a, b = left.get(key), right.get(key)
            if not equal_value(a, b):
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
    from .observations import enrich_run

    base = {
        "revision": doc["revision"],
        "created": created,
        "environment": env,
        "results": list(rows.values()),
    }
    try:
        return enrich_run(doc, model, base)
    except ValueError:
        raise Problem(422, "Проверьте ссылку CI, результаты проверок и состав трассы") from None


class Project:
    """One serialized writer per project. Run one multi-threaded server process."""

    def __init__(self, state, config):
        self.state = state
        self.config = config
        self.id = config["id"]
        self.lock = threading.Lock()
        from .catalog import connections

        with state.db() as db:
            self.spec, self.connections, self.version = connections(db, self.id)
        self.scope = self.id + ":" + self.version if self.version else self.id
        if self.spec:
            self.repo = LayerRepo(state, self.id, self.spec, self.connections, self.version)
        else:
            self.repo = Repo(
                state.home / "cache" / self.id, config["remote"], config["root"], config["base"]
            )
        self.invalid = False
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

    def references(self, model, revision):
        rid = self.repo.keys["tests"] if self.spec else self.id
        config = (self.repo.api.get(rid) if self.spec else None) or self.connections[rid]
        sha = self.repo.resolve(revision)[rid] if self.spec else revision
        web = config["web"]
        links = {}
        from .seed import SAMPLE_LINKS, sample_links

        sample = next((name for name in SAMPLE_LINKS
                       if config.get("remote") == str(self.state.home / "samples" / (name + ".git"))), None)
        if sample and not web:
            repo = self.repo.repos[rid] if self.spec else self.repo
            return sample_links(repo, sha, model["tests"], sample)
        if web:
            for tid, t in model["tests"].items():
                if not (loc := t.get("marker")):
                    continue
                links[tid] = {
                    "url": permalink(web, config["provider"], sha, loc),
                    "provider": config["provider"],
                    "sha": sha,
                }
        return links

    def source_paths(self, model, revision, fingerprints=None):
        """Resolve declarations only against the pinned Git tree of their own visible layer."""
        prefixes = tuple(d + "/" for d in self.config["code"].split(",") if d)
        candidates = sources(self.config, model) | {
            f"artifact:{component}:{i}": path
            for component, artifact in model["artifacts"].items()
            for i, path in enumerate(artifact["files"])
            if source_allowed(path, prefixes)
        }
        if not candidates:
            return {}
        heads = self.repo.resolve(revision) if self.spec else {self.id: revision}
        grouped = {}
        for ref, path in candidates.items():
            layer = "tests" if ref.startswith("tests:") else "code"
            rid = self.repo.keys[layer] if self.spec else self.id
            if self.spec and rid in self.repo.api:
                continue
            grouped.setdefault(rid, {})[ref] = path
        paths = {}
        for rid, names in grouped.items():
            repo = self.repo.repos[rid] if self.spec else self.repo
            available = repo.regular_sources(heads[rid], names.values())
            for ref, path in names.items():
                if path not in available:
                    continue
                paths[ref] = path
                if fingerprints is not None:
                    layer = "tests" if ref.startswith("tests:") else "code"
                    entry = fingerprints.setdefault((layer, path), (available[path], []))
                    entry[1].append(ref)
        return paths

    def select(self, branches, branch, revision):
        """Bind requests to an allowed ref before reading any files from that revision."""
        require(branch in branches, "Ветка недоступна", 404)
        if self.spec:
            self.repo.observe(branch)
        require(isinstance(revision, str) and SHA.fullmatch(revision), "Нужен SHA ревизии", 422)
        require(
            revision == branches[branch] or self.repo.is_ancestor(revision, branch),
            "Версия не принадлежит ветке", 404,
        )

    def report(self, revision, *, code=True):
        with self.state.db() as db:
            row = db.execute(
                "SELECT payload FROM runs WHERE project=? AND revision=? AND received>? ORDER BY id DESC LIMIT 1",
                (self.scope, revision, self.state.run_cutoff()),
            ).fetchone()
        if not row:
            return None
        report = json.loads(row[0])
        if not code:
            for result in report["results"]:
                result.pop("trace", None)
        return report

    def execute(self, action, actor, access, branch, query, payload):
        with self.lock:
            require(not self.invalid, "Настройки изменились. Обновите проект.", 409)
            try:
                if (
                    time.monotonic() - self.updated >= 5
                    or action in ("commit", "create", "run", "scan", "decision", "reconcile", "layer-status")
                    or not self.updated
                ):
                    self.repo.refresh()
                    self.updated = time.monotonic()
                return self._action(action, actor, access, branch, query, payload)
            except LayerReadError:
                if "none" in access.values():
                    raise Problem(
                        422, "Не удалось прочитать модель. Попросите владельца проверить пути."
                    ) from None
                raise

    def _action(self, action, actor, access, branch, query, body):
        repo, user = self.repo, actor["id"]
        base = self.config["base"]
        if action == "layer-status":
            from .pipeline import inspect

            require(self.spec and repo.api, "Настройки слоёв изменились", 409)
            heads = repo.main_heads()
            inspect(repo, heads)
            return {
                "version": self.version,
                "git": {
                    k: {"branch": repo.repos[rid].base, "sha": heads[rid]}
                    for k, rid in repo.keys.items()
                    if rid in repo.repos
                },
            }
        # Decisions concern model review. Publishing files through a pipeline
        # disables file editing without removing the assigned review role.
        if self.spec:
            access = layer_access(access, self.spec["layers"])
        granted = access
        if action in ("reconcile", "decision"):
            require(any(granted[k] != "none" for k in ("code", "tests")))
        if self.spec and repo.api:
            access = {
                k: ("read" if level == "edit" and repo.keys[k] in repo.api else level)
                for k, level in access.items()
            }
            missing = repo.missing(repo.main_heads())
            if missing:
                if action == "head":
                    return {"revision": None, "layout": self.version, "run": 0}
                if action == "workspace":
                    return {"pending": True, "missing": [k for k in missing if access[k] != "none"]}
                raise Problem(409, "Ожидается первая публикация слоёв через API")
        branches = {k: v for k, v in repo.branches().items() if k == base or k.startswith("atlas/")}
        require(base in branches, "Основная ветка не найдена", 404)
        # A comparison uses only its two explicit selectors, independent of the current UI branch.
        branch = base if action == "compare" else branch or base
        require(branch in branches, "Ветка недоступна", 404)
        if self.spec and branch != base:
            repo.observe(base)
        head = branches[branch]
        revision = head if action in ("head", "compare") else query.get("revision") or head
        if action in ("run", "scan", "decision"):
            revision = body.get("revision")
            require(
                body.get("project", self.id) == self.id and body.get("layout", self.version) == self.version,
                "Проверьте проект и конфигурацию", 409,
            )
            if action == "decision":
                require(
                    revision == head and query.get("revision", head) == head,
                    "Снимок изменился. Сверьте снова.", 409,
                )
        self.select(branches, branch, revision)
        if action in ("lens", "lens-index"):
            from .lens import project

            require(any(access[key] != "none" for key in ("code", "tests")))
            if action == "lens-index":
                return project.summaries(self, access, branches, branch, revision)
            return project.view(self, access, branches, branch, revision, query)
        if action == "head":
            return {
                "revision": head,
                "layout": self.version,
                "run": self.run_id(head) if access["tests"] != "none" else 0,
            }
        if action == "history":
            history = repo.history(branch, 60)
            if "none" in access.values():
                for h in history:
                    h["kind"] = "redacted"
                    h["subject"] = "Изменения в репозитории"
            return {"commits": history, "tags": [] if "none" in access.values() else repo.tags(branch)}

        if action in ("compare", "file"):
            from .comparison import comparison, layout, read_side

            baseline = branches[base], *layout(repo, branches[base])
            if action == "compare":
                return comparison(self, user, access, branches, baseline, query)
            model, _ = read_side(repo, revision, baseline, access)
            ref = query.get("ref")
            path = self.source_paths(model, revision).get(ref)
            require(path)
            layer = "tests" if ref.startswith("tests:") else "code"
            text = repo.source(revision, path, layer) if self.spec else repo.source(revision, path)
            return {"path": path, "text": text}

        trusted_files = repo.files(branches[base])
        try:
            _, trusted = parse_files(trusted_files)
        except Problem:
            if "none" in access.values():
                raise Problem(422, "Основная модель некорректна. Обратитесь к владельцу.") from None
            raise
        if not self.spec:
            access = layer_access(access, trusted["layers"])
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

        if action in ("draft", "validate", "commit", "create"):
            require(
                body.get("layout", "") == self.version, "Изменились настройки слоёв. Обновите проект.", 409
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
            if self.spec and repo.multi:
                require(
                    len({repo.locations[p][0] for p in changes}) <= 1,
                    "Сохраните изменения разных репозиториев по отдельности.",
                    422,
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
                return {"model": next_model, "references": self.references(next_model, revision)}
            sha = repo.commit(branch, head, changes, body.get("message"), user, actor["email"])
            self.draft(user, branch, layers, {"changes": {}})
            self.state.audit(user, action, self.id, branch, sha)
            return {"revision": sha}

        model = self.snapshot(revision, trusted, access, files)
        if action in ("scan", "reconcile", "decision"):
            from .scan import decide_scan, read_scan, store_scan

            if action == "scan":
                return store_scan(self, model, revision, branch, body)
            if action == "decision":
                return decide_scan(self, model, revision, branch, trusted, user, granted, body)
            return read_scan(self, model, revision, trusted, granted, revision == head)
        if action == "run":
            payload = json.dumps(check_run(body, model), ensure_ascii=False)
            with self.state.db() as db:
                db.execute(
                    "INSERT INTO runs(project,revision,payload,received) VALUES(?,?,?,?)",
                    (self.scope, revision, payload, int(time.time())),
                )
                self.state.prune_runs(db)
            self.state.audit("CI", "report", self.id, branch, revision)
            return {"revision": revision}
        if action == "create":
            require(bool(layers) and revision == head and not query.get("revision"))
            if body.get("revision") != head:
                raise Conflict("Обновите страницу. Ветка уже изменилась.")
            work = "atlas/" + user + "/" + secrets.token_hex(5)
            if self.spec:
                repo.create(work, revision, access)
            else:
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
        require(action == "workspace", "Неизвестный запрос", 404)
        return self.workspace(user, access, branches, branch, revision, model, writable)

    def workspace(self, user, access, branches, branch, revision, model, writable, *, fingerprints=None):
        from .evidence import visible_evidence

        repo, base = self.repo, self.config["base"]
        runs = access["tests"] != "none"
        info = {
            "revision": revision,
            "head": branches[branch],
            "branch": branch,
            "base": base,
            "project": self.id,
            "user": user,
            "access": {k: v for k, v in access.items() if "." not in k or v != "none"},
            "writable": writable,
            "sources": self.source_paths(model, revision, fingerprints),
            "layout": self.version,
            "references": self.references(model, revision),
            "multiple": bool(self.spec and repo.multi),
            "run": self.run_id(revision) if runs else 0,
            "report": self.report(revision, code=access["code"] != "none") if runs else None,
            "evidence": visible_evidence(self, revision, access),
            "branches": [base] + [k for k in branches if k != base and k.startswith("atlas/")],
        }
        if self.spec:
            heads = repo.resolve(revision)
            info["layers"] = {
                layer: {
                    "repository": part["repository"],
                    "sha": heads[repo.keys[layer]],
                    "source": part.get("source", "git"),
                    "branch": part.get("base")
                    or (
                        branch
                        if branch != base and branch in repo.refs[repo.keys[layer]]
                        else repo.repos[repo.keys[layer]].base
                    ),
                }
                for layer, part in self.spec["layers"].items()
                if access.get(layer, "none") != "none"
            }
        return {"source": info, "model": model}

    def run_id(self, sha):
        with self.state.db() as db:
            return db.execute(
                "SELECT coalesce(max(id),0) FROM runs WHERE project=? AND revision=? AND received>?",
                (self.scope, sha, self.state.run_cutoff()),
            ).fetchone()[0]
