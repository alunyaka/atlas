"""Server-owned connections and validated multi-layer project settings."""

from contextlib import nullcontext
import json
import os
import re
import secrets
from tempfile import TemporaryDirectory
from pathlib import Path
from urllib.parse import urlsplit

from .admin import key, LAYERS, permissions
from .atlas import valid_layer
from .links import safe_path
from .repo import Repo, MANIFEST, MAX_FILES
from .service import Problem, require, parse_files
from . import pipeline


def defaults(remote):
    if remote.startswith("/"):
        return "", "github"
    if remote.startswith(("https://", "ssh://")):
        parsed = urlsplit(remote)
        host = parsed.netloc.split("@")[-1] if remote.startswith("https") else parsed.hostname
        if not host:
            raise ValueError("Укажите хост Git")
        path = parsed.path.strip("/")
    else:
        host, _, path = remote.split("@")[-1].partition(":")
        path = path.strip("/")
    return "https://" + host + "/" + path.removesuffix(".git"), (
        "gitlab" if "gitlab" in host.lower() else "github"
    )


def hosts():
    return [h.strip().lower() for h in os.getenv("ATLAS_GIT_HOSTS", "").split(",") if h.strip()]


def check(condition, msg):
    require(condition, msg, 422)


def identity(value):
    check(isinstance(value, str), "Укажите идентификатор")
    try:
        return key(value)
    except ValueError as exc:
        raise Problem(422, str(exc)) from None


def records(db):
    return {r["id"]: dict(r) for r in db.execute("SELECT * FROM repositories ORDER BY id")}


def connections(db, project):
    row = db.execute("SELECT spec,version FROM layouts WHERE project=?", (project,)).fetchone()
    spec = json.loads(row["spec"]) if row else None
    ids = (
        {layer["repository"] for layer in spec["layers"].values() if not pipeline.is_api(layer)}
        if spec
        else {project}
    )
    repos = records(db)
    return spec, {k: repos[k] for k in sorted(ids)}, row["version"] if row else ""


def website(body):
    web, provider = body.get("web", ""), body.get("provider", "github")
    check(
        isinstance(web, str)
        and (
            not web
            or (
                len(web) < 1024
                and re.fullmatch(r"https://[A-Za-z0-9][A-Za-z0-9.-]*(?::[0-9]+)?(?:/[\w.~-]+)+/?", web)
                and not any(x in (".", "..") for x in web.split("/"))
            )
        ),
        "Нужен HTTPS-адрес проекта без параметров и пароля",
    )
    web = web.rstrip("/").removesuffix(".git")
    check(provider in ("github", "gitlab"), "Выберите GitHub или GitLab")
    return web, provider


def save_repo(state, body, local=False):
    name = identity(body.get("id"))
    web, provider = website(body)
    with state.db() as db:
        prev = records(db).get(name)
        if body.get("edit"):
            require(prev, "Репозиторий не найден", 404)
            enabled = body.get("enabled", True)
            check(type(enabled) is bool, "Проверьте доступность репозитория")
            db.execute(
                "UPDATE repositories SET web=?,provider=?,enabled=? WHERE id=?",
                (web, provider, enabled, name),
            )
            return {"id": name}
        require(not prev, "Этот идентификатор репозитория уже занят", 409)
    remote = body.get("remote")
    base = body.get("base", "main")
    check(
        isinstance(remote, str)
        and 0 < len(remote) <= 1024
        and isinstance(base, str)
        and 0 < len(base) <= 200
        and not base.startswith("atlas/"),
        "Проверьте адрес и основную ветку",
    )
    if not local:
        # Only repositories on hosts designated by the server operator may be added from the UI.
        match = re.fullmatch(r"(?:https://|ssh://(?:git@)?|git@)([a-zA-Z0-9.-]+)(?:/|:)[\w./~-]+", remote)
        require(match and match[1].lower() in hosts(), "Хост не разрешён в ATLAS_GIT_HOSTS", 403)
        check(bool(web), "Укажите сайт репозитория")
    with TemporaryDirectory(dir=state.home) as tmp:
        repo = Repo(Path(tmp), remote, "", base)
        repo.refresh()
        check(base in repo.branches(), "Основная ветка не найдена")
    with state.db() as db:
        db.execute("INSERT INTO repositories VALUES(?,?,?,?,?,1)", (name, remote, base, web, provider))
    return {"id": name}


def listing(state):
    with state.db() as db:
        repos = records(db)
        projects = []
        for row in db.execute(
            """SELECT p.id,p.title,p.root,l.spec,l.version FROM projects p
              LEFT JOIN layouts l ON l.project=p.id ORDER BY p.title"""
        ):
            info = dict(row)
            spec = info.pop("spec")
            info["layers"] = json.loads(spec)["layers"] if spec else None
            info["publications"] = {}
            for layer, part in (info["layers"] or {}).items():
                if pipeline.is_api(part):
                    info["publications"][layer] = pipeline.status(db, part)
                    part.pop("channel")
            projects.append(info)
    return {"repositories": list(repos.values()), "projects": projects, "hosts": hosts()}


def legacy_layers(config, repo):
    """Offer the exact current manifest paths when migrating a local-root project."""
    root = config["root"]
    fields = repo.files(repo.branches()[config["base"]])
    _, manifest = parse_files(fields)
    return {
        k: {"repository": config["id"], "paths": [(root + "/" if root else "") + p for p in paths]}
        for k, paths in manifest["layers"].items()
    }


def prepare(state, body, actor, save, updating=None):
    from .layers import LayerRepo

    name = identity(body.get("id"))
    title = body.get("title")
    check(
        isinstance(title, str) and 0 < len(title.strip()) <= 150 and title.isprintable(),
        "Укажите название проекта",
    )
    inputs = body.get("layers")
    check(isinstance(inputs, dict) and set(LAYERS) <= inputs.keys() and all(map(valid_layer, inputs)), "Задайте три слоя проекта")
    with state.db() as db:
        repos = records(db)
        previous = db.execute(
            """SELECT p.*,l.version,l.spec FROM projects p LEFT JOIN layouts l
        ON p.id=l.project WHERE p.id=?""",
            (name,),
        ).fetchone()
        if body.get("edit"):
            require(previous, "Проект не найден", 404)
            require(
                previous["version"] == body.get("version"), "Настройки изменились. Обновите страницу.", 409
            )
        else:
            require(not previous, "Этот ID проекта уже занят", 409)
    old = json.loads(previous["spec"])["layers"] if previous and previous["spec"] else {}
    layers = {}
    for layer in (*LAYERS, *sorted(inputs.keys() - set(LAYERS))):
        part = inputs[layer]
        check(isinstance(part, dict), "Проверьте слой " + layer)
        rid = identity(part.get("repository"))
        source = part.get("source", "git")
        check(source in ("git", "api"), f"{layer} — выберите Git или API")
        if source == "git":
            check(rid in repos and repos[rid]["enabled"], f"{layer} — выберите доступный репозиторий")
        paths = part.get("paths")
        check(isinstance(paths, list) and 0 < len(paths) <= MAX_FILES, f"{layer} — укажите путь к .atlas")
        for path in paths:
            check(
                safe_path(path)
                and len(path.encode()) <= 1024
                and all(len(p.encode()) <= 255 for p in path.split("/"))
                and path.endswith(".atlas"),
                f"{layer} — нужен относительный путь к файлу .atlas",
            )
        check(len(set(paths)) == len(paths), f"{layer} — один и тот же файл указан дважды")
        layers[layer] = {"repository": rid, "paths": paths}
        if source == "api":
            base = part.get("base", "main")
            check(
                isinstance(base, str)
                and 0 < len(base) <= 200
                and re.fullmatch(r"[\w.-]+(?:/[\w.-]+)*", base)
                and ".." not in base
                and not base.startswith(("atlas/", "-", "."))
                and not base.endswith("."),
                f"{layer} — проверьте название ветки",
            )
            web, provider = website(part)
            layers[layer].update(source="api", base=base, web=web, provider=provider)
            before = old.get(layer, {})
            same = all(layers[layer][k] == before.get(k) for k in ("source", "repository", "base", "paths"))
            layers[layer]["channel"] = before["channel"] if same else secrets.token_hex(18)
    check(sum(len(l["paths"]) for l in layers.values()) <= MAX_FILES, "Слишком много файлов")
    used = {
        part["repository"]: repos[part["repository"]]
        for part in layers.values()
        if not pipeline.is_api(part)
    }
    spec = {"layers": layers}
    with TemporaryDirectory(dir=state.home) as tmp:
        stack = LayerRepo(state, name, spec, used, "", Path(tmp))
        stack.refresh()
        heads = stack.main_heads()
        model = pipeline.inspect(stack, heads)
        if model and model["product"]:
            spec["product"] = model["product"]["id"]
    result = {
        "id": name,
        "product": model["product"]["title"] if model and model["product"] else None,
        "files": sum(len(part["paths"]) for k, part in layers.items() if heads.get(stack.keys[k])),
        "modules": len(model["modules"]) if model else 0,
        "tests": len(model["tests"]) if model else 0,
        "heads": heads,
        "pending": stack.missing(heads),
        "api": [k for k, p in layers.items() if pipeline.is_api(p)],
    }
    if not save:
        return result
    primary = (
        {"remote": "", "base": stack.base}
        if pipeline.is_api(layers["analysis"])
        else used[layers["analysis"]["repository"]]
    )
    encoded = json.dumps(spec, ensure_ascii=False)
    with updating(name) if updating else nullcontext(), state.db() as db:
        db.execute("BEGIN IMMEDIATE")
        if previous:
            require(
                stack.api_heads(db) == stack.published,
                "Во время проверки обновился слой. Повторите сохранение.",
                409,
            )
            if previous["spec"] != encoded:
                require(
                    not db.execute("SELECT 1 FROM drafts WHERE project=?", (name,)).fetchone(),
                    "В проекте есть черновики. Завершите их перед изменением путей.",
                    409,
                )
            # Do not transfer a local file-reading grant to another repository.
            code, tests = previous["code"], previous["tests"]
            for layer in old.keys() | layers.keys():
                if old.get(layer, {}).get("channel") != layers.get(layer, {}).get("channel"):
                    db.execute("DELETE FROM layer_keys WHERE project=? AND layer=?", (name, layer))
            if pipeline.is_api(layers["code"]) or layers["code"]["repository"] != old.get("code", {}).get(
                "repository", name
            ):
                code = ""
            if pipeline.is_api(layers["tests"]) or layers["tests"]["repository"] != old.get(
                "tests", {}
            ).get("repository", name):
                tests = ""
            db.execute(
                "UPDATE projects SET title=?,remote=?,base=?,root='',code=?,tests=? WHERE id=?",
                (title.strip(), primary["remote"], primary["base"], code, tests, name),
            )
            if previous["spec"] != encoded:
                db.execute("UPDATE projects SET token=NULL WHERE id=?", (name,))

        else:
            db.execute(
                "INSERT INTO projects VALUES(?,?,?,'',?,'','',NULL)",
                (name, title.strip(), primary["remote"], primary["base"]),
            )
            db.execute("INSERT INTO grants VALUES(?,?,?)", (actor, name, json.dumps(permissions("owner"))))
        version = previous["version"] if previous and previous["spec"] == encoded else secrets.token_hex(10)
        db.execute("INSERT OR REPLACE INTO layouts VALUES(?,?,?)", (name, encoded, version))
    return result
