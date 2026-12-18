"""Offline refresh of the local Compose examples. Never contact a configured remote."""

from contextlib import redirect_stdout
import io
import json
from pathlib import Path
import secrets
from tempfile import TemporaryDirectory
import time

from . import demo_git, seed
from .admin import Store, digest, permissions
from .demo_git import Conflict
from .layers import LayerRepo
from .local_demo import PROJECT, SAMPLES, require
from .repo import MANIFEST


def service_lock(folder, *, exclusive):
    """The server holds a shared lock. An offline update needs the whole volume."""
    import fcntl

    lock = (folder / ".demo-service").open("a")
    try:
        fcntl.flock(lock, (fcntl.LOCK_EX if exclusive else fcntl.LOCK_SH) | fcntl.LOCK_NB)
    except BlockingIOError:
        lock.close()
        raise SystemExit("Том занят. Остановите сервер или дождитесь завершения обновления.") from None
    return lock


def _check(condition, message):
    if not condition:
        raise Conflict(message)


def _origin(state, name):
    path = state.home / "samples" / (name + ".git")
    _check(path.resolve() == path, "Символьная ссылка вместо локального репозитория.")
    return path


def _ownership(db, origin, name):
    """An ID alone is never sufficient. Reject aliases and user-owned consumers."""
    project = db.execute("SELECT * FROM projects WHERE id=?", (name,)).fetchone()
    repo = db.execute("SELECT * FROM repositories WHERE id=?", (name,)).fetchone()
    for row in db.execute("SELECT id,remote FROM repositories WHERE id<>?", (name,)):
        if row["remote"].startswith("/") and Path(row["remote"]).resolve() == origin:
            raise Conflict("Репозиторий подключён под другим именем.")
    for row in db.execute("SELECT id,remote FROM projects WHERE id<>?", (name,)):
        if name == "marketplace" and row["id"] == PROJECT:
            continue
        if row["remote"].startswith("/") and Path(row["remote"]).resolve() == origin:
            raise Conflict("Репозиторий используется другим проектом.")
    for row in db.execute("SELECT project,spec FROM layouts"):
        if row["project"] == name:
            raise Conflict("Источники проекта настроены вручную.")
        if name == "marketplace" and row["project"] == PROJECT:
            continue  # The only expected consumer, checked together with its publications.
        for layer in json.loads(row["spec"])["layers"].values():
            if layer.get("source") != "api" and layer["repository"] == name:
                raise Conflict("Репозиторий используется другим проектом.")
    if not project:
        _check(name in ("atlas", "storefront") and not repo and not origin.exists(),
               "Проект отсутствует или имя уже занято.")
        return False
    root = {"atlas": "examples/atlas", "helpdesk": "atlas"}.get(name, "")
    _check(repo and repo["enabled"] and origin.is_dir() and project["root"] == root
           and project["remote"] == repo["remote"] == str(origin)
           and project["base"] == repo["base"] == "main",
           "Изменён или недоступен штатный локальный источник.")
    return True


def _verify_installation(state, db):
    # A project id alone is not proof that this is a legacy demo volume.
    for name in ("helpdesk", "marketplace"):
        try:
            path = _origin(state, name)
            if db.execute("SELECT 1 FROM projects WHERE id=? AND remote=?", (name, str(path))).fetchone():
                demo_git.verify_release(path, name, SAMPLES[name][0])
                return
        except Conflict:
            continue
    raise Conflict("Не удалось подтвердить исходную установку демо.")


def _market_plan(db, origin, fresh):
    """Only advance the original pair of Git + API projects, or leave both alone."""
    row = db.execute("SELECT spec,version FROM layouts WHERE project=?", (PROJECT,)).fetchone()
    error = "Изменены источники market-ci. Проверьте настройки пары проектов."
    _check(row and db.execute(
        "SELECT 1 FROM projects WHERE id=? AND remote=? AND root='' AND base='main'", (PROJECT, str(origin))
    ).fetchone(), error)
    spec = json.loads(row["spec"])
    previous = demo_git.git(origin, "rev-parse", "refs/heads/main")
    manifest = json.loads(demo_git.git(origin, "show", f"{previous}:{MANIFEST}"))
    paths = manifest["layers"]
    layers = spec["layers"]
    _check(json.loads(demo_git.git(fresh, "show", "main:" + MANIFEST)) == manifest
           and spec["product"] == manifest["product"] and set(layers) == set(paths) == {"analysis", "code", "tests"}
           and layers["analysis"] == {"repository": "marketplace", "paths": paths["analysis"]}, error)
    other_channels = {
        part.get("channel") for item in db.execute("SELECT spec FROM layouts WHERE project<>?", (PROJECT,))
        for part in json.loads(item["spec"])["layers"].values()
    }
    publications = []
    for key in ("code", "tests"):
        part = layers[key]
        _check(part.get("source") == "api" and part["repository"] == "marketplace"
               and part["paths"] == paths[key] and part.get("base") == "main"
               and part.get("channel") and part["channel"] not in other_channels, error)
        other_channels.add(part["channel"])
        last = db.execute(
            "SELECT * FROM publications WHERE channel=? ORDER BY sequence DESC LIMIT 1", (part["channel"],)
        ).fetchone()
        _check(last and last["sha"] == previous and json.loads(last["files"]) == {
            p: demo_git.read_text(origin, "show", f"{previous}:{p}") for p in paths[key]
        }, "Есть самостоятельная публикация market-ci. Оба проекта оставлены без изменений.")
        files = {p: demo_git.read_text(fresh, "show", "main:" + p) for p in paths[key]}
        publications.append((part["channel"], last["sequence"] + 1, json.dumps(files, ensure_ascii=False)))
    return row["version"], publications


def sync_market(db, revision, plan):
    """Append both publications and their snapshot without touching any API key."""
    version, publications = plan
    for channel, sequence, files in publications:
        db.execute("INSERT INTO publications VALUES(?,?,?,?,?)",
                   (channel, revision, sequence, int(time.time()), files))
    heads = dict.fromkeys(("marketplace", "api:code", "api:tests"), revision)
    db.execute("INSERT INTO snapshots VALUES(?,?,?,?,?,?)",
               (PROJECT, version, "main", LayerRepo.ref(heads), json.dumps(heads), time.time_ns()))


def _journal(db, name, changes):
    # Commit the undo record BEFORE switching Git. Its removal and the new
    # publications, reports and project rows are a single SQLite transaction.
    db.execute("CREATE TABLE IF NOT EXISTS demo_update (name TEXT PRIMARY KEY, changes TEXT NOT NULL)")
    db.execute("INSERT INTO demo_update VALUES(?,?)", (name, json.dumps(changes)))
    db.commit()


def recover(state):
    """Recover an interrupted switch before accepting requests or retrying."""
    with state.db() as db:
        if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='demo_update'").fetchone():
            return
        db.execute("BEGIN IMMEDIATE")
        for name, pending in db.execute("SELECT name,changes FROM demo_update").fetchall():
            require(name in SAMPLES, "Неизвестный проект в журнале обновления.")
            origin = _origin(state, name)
            changes = json.loads(pending)
            if "install" in changes:
                # A staged addition has no previous refs. Do not delete its files.
                if origin.exists():
                    token = changes["install"]
                    marker = origin / "atlas-install"
                    require(marker.is_file() and marker.read_text() == token,
                            "Источник изменился после сбоя. Автоматическое восстановление остановлено.")
                    origin.rename(state.home / (".interrupted-" + token + ".git"))
            else:
                try:
                    demo_git.apply_refs(origin, changes["refs"], undo=True)
                except Conflict as error:
                    raise SystemExit(f"{name} · восстановление остановлено. {error}") from None
            db.execute("DELETE FROM demo_update WHERE name=?", (name,))
            print(f"{name} · восстановлено состояние перед прерванным обновлением")


def _install_data(db, staged, name, origin, revision, mapping, market, added):
    with staged.db() as source:
        if added:
            p = source.execute("SELECT * FROM projects WHERE id=?", (name,)).fetchone()
            db.execute("INSERT INTO repositories VALUES(?,?, 'main','', 'github',1)", (name, str(origin)))
            db.execute("INSERT INTO projects VALUES(?,?,?,?,'main',?,?,NULL)",
                       (name, p["title"], str(origin), p["root"], p["code"], p["tests"]))
            db.execute("INSERT INTO grants VALUES('demo',?,?)", (name, json.dumps(permissions(SAMPLES[name][1]))))
        if name == "atlas":
            for row in source.execute("SELECT * FROM runs WHERE project='atlas'"):
                sha = mapping[row["revision"]]
                report = json.loads(row["payload"]) | {"revision": sha}
                db.execute("INSERT INTO runs(project,revision,payload,received) VALUES('atlas',?,?,?)",
                           (sha, json.dumps(report, ensure_ascii=False), row["received"]))
            for row in source.execute("SELECT * FROM evidence WHERE project='atlas'"):
                db.execute("INSERT INTO evidence VALUES('atlas',?,?)", (mapping[row["revision"]], row["payload"]))
        if market:
            sync_market(db, revision, market)
        db.execute("INSERT INTO audit VALUES(NULL,?,?,?,?,?,?)",
                   (int(time.time()), "demo", "demo-update", name, "main", revision))
        db.execute("DELETE FROM demo_update WHERE name=?", (name,))


def update_project(state, name):
    """Stage a complete release on the same filesystem. Commit one independent group."""
    origin = _origin(state, name)
    title = SAMPLES[name][0]
    with state.db() as db:
        exists = _ownership(db, origin, name)
        if not exists:
            _verify_installation(state, db)
    with TemporaryDirectory(dir=state.home, prefix=".demo-stage-") as folder:
        staged = Store(Path(folder))
        with redirect_stdout(io.StringIO()):
            seed.sample(staged, name, title)
        fresh = _origin(staged, name)
        new = demo_git.git(fresh, "rev-parse", "refs/heads/main")
        with state.db() as db:
            db.execute("BEGIN IMMEDIATE")
            _check(exists == _ownership(db, origin, name), "Настройки изменились. Повторите обновление.")
            market = None
            if name == "marketplace":
                demo_git.verify_release(origin, name, title)
                try:
                    market = _market_plan(db, origin, fresh)
                except (json.JSONDecodeError, KeyError, TypeError) as error:
                    raise Conflict("Не удалось проверить манифест и публикации market-ci.") from error
            if exists:
                drafts = {r[0] for r in db.execute("SELECT branch FROM drafts WHERE project=?", (name,))}
                updates, mapping = demo_git.prepare(origin, fresh, name, title, drafts=drafts)
                if not updates:
                    return "без изменений"
                _journal(db, name, {"refs": updates})
            else:
                token = secrets.token_hex(16)
                (fresh / "atlas-install").write_text(token)
                mapping = {sha: sha for sha in demo_git.git(fresh, "show-ref", "--hash").splitlines()}
                _journal(db, name, {"install": token})
        try:
            with state.db() as db:
                db.execute("BEGIN IMMEDIATE")
                if exists:
                    demo_git.apply_refs(origin, updates)
                else:
                    fresh.rename(origin)
                _install_data(db, staged, name, origin, mapping[new], mapping, market, not exists)
        except Exception:
            recover(state)
            raise
    return "обновлён" if exists else "добавлен"


def update(state, password):
    """Verify the existing demo administrator, then skip conflicts independently."""
    require(not (state.home / ".demo-pending").exists(), "Сначала завершите начальную установку демо.")
    try:
        session = state.login("demo", password)
    except TimeoutError:
        raise SystemExit("Слишком много попыток. Повторите через пять минут.") from None
    require(session, "Неверный пароль администратора demo.")
    with state.db() as db:
        db.execute("DELETE FROM sessions WHERE id=?", (digest(session),))
        db.commit()
        require(db.execute("SELECT 1 FROM administrators WHERE user='demo'").fetchone(),
                "Нужны права администратора demo.")
        require(db.execute("SELECT 1 FROM projects WHERE id IN ('helpdesk','marketplace')").fetchone()
                and (state.home / "samples").is_dir(), "Штатная установка демо не найдена.")
    recover(state)
    skipped = []
    for name in SAMPLES:
        group = (name, PROJECT) if name == "marketplace" else (name,)
        try:
            result = update_project(state, name)
        except Conflict as error:
            skipped.extend(group)
            result = f"пропущен · {error}"
        for project in group:
            print(f"{project} · {result}")
    require(not skipped, "Не обновлены проекты: " + ", ".join(skipped))
    print("OK · Atlas · демопроекты обновлены")
