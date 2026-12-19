"""Atlas multi-user WSGI app. Use one threaded process per data directory."""

from contextlib import ExitStack, contextmanager, nullcontext
import hmac
import json
import logging
import os
import sqlite3
import threading
import time
from http import HTTPStatus
from http.cookies import CookieError, SimpleCookie
from urllib.parse import parse_qs

from . import catalog, pipeline, plugins
from pathlib import Path
from .admin import Store, digest, home, permissions
from .lens import catalog as directory, catalog_store
from .lens.indexer import CatalogIndexer
from .lens.index_store import service_signature
from .lens.viewer import STATIC as VIEW_ASSETS
from .repo import Conflict, RepoError
from .service import Problem, Project, require
from .web import static_file

POST = {
    "layer-key",
    "publish",
    "repository",
    "check-project",
    "save-project",
    "login",
    "auth-start",
    "logout",
    "create",
    "commit",
    "validate",
    "draft",
    "run",
    "scan",
    "decision",
    "catalog/v1/publish",
}
GET = {
    "layer-status",
    "publisher",
    "catalog",
    "paths",
    "session",
    "auth-providers",
    "workspace",
    "head",
    "history",
    "diff",
    "compare",
    "reconcile",
    "file",
    "files",
    "lens",
    "catalog/v1/services",
    "catalog/v1/packages",
    "catalog/v1/contracts",
    "catalog/v1/map",
}
LOG = logging.getLogger("atlas")
LIMIT = 16 * 1024 * 1024
HEADERS = [
    ("Cache-Control", "private, no-store"),
    ("X-Content-Type-Options", "nosniff"),
    (
        "Content-Security-Policy",
        "default-src 'self'; img-src 'self' data:; style-src 'self' 'unsafe-inline'; object-src 'none'; "
        "base-uri 'none'; frame-ancestors 'none'; form-action 'self'",
    ),
    ("Referrer-Policy", "same-origin"),
    ("X-Frame-Options", "DENY"),
]


def payload(environ):
    require(
        environ.get("CONTENT_TYPE", "").partition(";")[0].strip().lower() == "application/json",
        "Нужен JSON",
        415,
    )
    try:
        n = int(environ.get("CONTENT_LENGTH") or "0")
        require(0 < n <= LIMIT, "Нужен запрос от 1 байта до 16 МиБ", 413)
        body = json.loads(environ["wsgi.input"].read(n).decode("utf-8"))
        # Reject unpaired UTF-16 surrogate escapes before saving any draft.
        json.dumps(body, ensure_ascii=False, allow_nan=False).encode()
    except Problem:
        raise
    except (ValueError, RecursionError):
        raise Problem(400, "Некорректный JSON") from None
    require(isinstance(body, dict), "Ожидается объект JSON", 400)
    return body


class App:
    def __init__(self, state, secure=True):
        self.state = state
        self.providers = plugins.load_plugins(state, secure)
        state.revoke_plugins(self.providers)
        self.secure = secure
        self.cookie = "__Host-atlas" if secure else "atlas_local"
        self.projects = {}
        self.lock = threading.Lock()
        self.catalog_lock = threading.Lock()
        self.heads = {}
        value = os.getenv("ATLAS_CATALOG_INTERVAL", "60")
        if not (value.isascii() and value.isdecimal() and len(value) <= 5 and 5 <= int(value) <= 86400):
            raise ValueError("ATLAS_CATALOG_INTERVAL должно быть от 5 до 86400")
        self.index = CatalogIndexer(state, self.index_service, interval=int(value))

    @contextmanager
    def updating(self, pid):
        # Fetch and validate first. Keep other projects available during Git I/O.
        with self.lock:
            current = self.projects.get(pid)
        with current.lock if current else nullcontext():
            with self.lock:
                late = self.projects.get(pid)
                with late.lock if late and late is not current else nullcontext():
                    yield
                    if late:
                        late.invalid = True
                        self.projects.pop(pid, None)
                    self.heads.pop(pid, None)
        self.index.notify(pid)

    def __call__(self, env, start_response):
        headers = list(HEADERS)
        status = 200
        kind = "application/json; charset=utf-8"
        method, path = env["REQUEST_METHOD"], env.get("PATH_INFO", "/")
        try:
            if path == "/healthz" and method in ("GET", "HEAD"):
                with self.state.db() as db:
                    db.execute("SELECT id FROM projects LIMIT 1").fetchone()
                data = {"ok": True}
            elif path.startswith("/auth/"):
                name, _, action = path[6:].partition("/")
                require(name in self.providers and action in ("metadata", "callback"), "Неизвестный метод", 404)
                if action == "metadata":
                    require(method == "GET", "Метод не поддерживается", 405)
                    kind, data = "application/xml; charset=utf-8", plugins.metadata(self.providers[name])
                else:
                    require(method == "POST", "Метод не поддерживается", 405)
                    target, token = plugins.finish(self.state, name, self.providers[name], env)
                    if token:
                        self.set_cookie(headers, token)
                    status, data = 303, b""
                    headers.append(("Location", target))
            elif path.startswith("/api/"):
                action = path[5:]
                require(action in POST | GET, "Неизвестный метод", 404)
                require(method == ("POST" if action in POST else "GET"), "Метод не поддерживается", 405)
                data = self.api(action, env, headers)
            else:
                require(method in ("GET", "HEAD"), "Метод не поддерживается", 405)
                if path in ("/view.js", "/view.css"):
                    asset, mime = VIEW_ASSETS[path]
                    resource = mime + "; charset=utf-8", asset.read_bytes()
                else:
                    resource = static_file(path)
                require(resource, "Страница не найдена", 404)
                kind, data = resource
                # Hash-only navigation can revalidate the SVG sprite.
                # Project data and every API response still use no-store.
                if kind == "image/svg+xml":
                    headers = [(key, value) for key, value in headers if key != "Cache-Control"]
                    headers.append(("Cache-Control", "private, max-age=3600"))
        except Problem as exc:
            status, data = exc.status, {"error": str(exc)}
        except (RepoError, Conflict) as exc:
            status, data = (409 if isinstance(exc, Conflict) else 502), {"error": str(exc)}
        except Exception:
            LOG.exception("Atlas request failed")
            status, data = 500, {"error": "Внутренняя ошибка Atlas. Смотрите журнал сервера."}
        if not isinstance(data, bytes):
            data = json.dumps(data, ensure_ascii=False).encode("utf-8", "replace")
        headers.extend([("Content-Type", kind), ("Content-Length", str(len(data)))])
        start_response(f"{status} {HTTPStatus(status).phrase}", headers)
        return [b"" if method == "HEAD" else data]

    def set_cookie(self, headers, token):
        flags = f"; Path=/; HttpOnly; SameSite=Lax; Max-Age={28800 if token else 0}"
        headers.append(
            ("Set-Cookie", self.cookie + "=" + token + flags + ("; Secure" if self.secure else ""))
        )

    def service(self, pid, ci_token=None):
        """Resolve the current configuration in the same lock as project edits."""
        with self.lock:
            if pid not in self.projects or ci_token is not None:
                with self.state.db() as db:
                    latest = db.execute("SELECT * FROM projects WHERE id=?", (pid,)).fetchone()
                    require(latest, "Проект недоступен", 404)
                    if ci_token is not None:
                        require(latest["token"] == ci_token)
                if pid not in self.projects:
                    self.projects[pid] = Project(self.state, latest)
            return self.projects[pid]

    def notify_head(self, service, head):
        pid = service.id
        with self.lock:
            if service.invalid or not head or self.heads.get(pid) == head:
                return
            self.heads[pid] = head
        try:
            self.index.store.changed(pid, head)
        except sqlite3.Error:
            # An accepted publication must stay successful even on a cache failure.
            LOG.warning("Catalog status unavailable for %s", pid)
        self.index.notify(pid)

    def index_service(self, pid):
        # Administrative changes outside this process do not call updating().
        # Never tag documents from an older Project with the new file grants.
        current = self.service(pid)
        if service_signature(current) != self.index.store.signature(pid):
            with self.updating(pid):
                pass
            current = self.service(pid)
            require(service_signature(current) == self.index.store.signature(pid),
                    "Настройки проекта изменились", 409)
        return current

    def catalog_api(self, action, env, query, projects=None):
        """Explicit Bearer credentials never fall back to a browser session."""
        kind = action.rsplit("/", 1)[1]
        write = kind == "publish"
        try:
            length = env.get("CONTENT_LENGTH") or "0"
            require(length.isdecimal() and not env.get("HTTP_TRANSFER_ENCODING"), "Неверная длина", 400)
            require(write or int(length) == 0, "Неожиданное тело запроса", 400)
            if projects is not None:
                from .lens import organization

                result = organization.search(self.state, projects, self.index.store.read, kind, query, indexed=True)
            else:
                header = env.get("HTTP_AUTHORIZATION", "")
                require(header.startswith("Bearer "), "Требуется ключ каталога", 401)
                token = header[7:]
                config = self.state.home / "catalog.json"
                db = self.state.home / "catalog.sqlite3"
                require(config.is_file() and not config.is_symlink(),
                        "Каталог не настроен для работы с ключами", 503)
                doc = None
                if write:
                    catalog_store.authorize(catalog_store.registry(config), token, write=True)
                    require(not query, "Публикация не принимает параметры", 400)
                    require(env.get("CONTENT_TYPE", "").partition(";")[0].strip().lower() == "application/json",
                            "Нужен JSON", 415)
                    require(0 < int(length) <= catalog_store.MAX_BYTES, "Допустимый размер до 8 МиБ", 413)
                    raw = env["wsgi.input"].read(int(length))
                    require(len(raw) == int(length), "Получена часть снимка", 400)
                    doc = catalog_store.parse_json(raw)
                result = directory.dispatch(config, db, token, kind, query, doc)
            body = catalog_store.canonical(result).encode()
            require(len(body) <= directory.MAX_RESPONSE, "Уменьшите размер страницы", 413)
            return body
        except Problem:
            raise
        except catalog_store.CatalogError as exc:
            raise Problem(exc.status, str(exc)) from None
        except (ValueError, KeyError, TypeError, RecursionError, OverflowError):
            raise Problem(400, "Проверьте параметры каталога") from None
        except (OSError, sqlite3.Error):
            raise Problem(503, "Каталог недоступен. Проверьте конфигурацию.") from None

    def api(self, action, env, headers):
        is_directory = action.startswith("catalog/v1/")
        strict = is_directory or action == "lens"
        try:
            args = parse_qs(env.get("QUERY_STRING", ""), max_num_fields=20,
                            keep_blank_values=strict, strict_parsing=strict)
            query = {k: v[0] for k, v in args.items()}
        except ValueError:
            raise Problem(400, "Некорректные параметры") from None
        if strict:
            require(all(len(v) == 1 for v in args.values()), "Повторяются параметры", 400)
        if is_directory and (action in POST or "HTTP_AUTHORIZATION" in env):
            return self.catalog_api(action, env, query)
        if action == "lens":
            require(set(query) <= {"project", "branch", "revision", "base", "layer"},
                    "Проверьте параметры карты", 400)
        project = query.get("project", "")
        branch = query.get("branch", "")
        if action == "publish":
            header = env.get("HTTP_AUTHORIZATION", "")
            layer = query.get("layer", "")
            with self.state.db() as db:
                pipeline.authorize(db, project, layer, header)
            body = payload(env)
            with self.lock:
                if project not in self.projects:
                    with self.state.db() as db:
                        cfg = db.execute("SELECT * FROM projects WHERE id=?", (project,)).fetchone()
                    self.projects[project] = Project(self.state, cfg)
                service = self.projects[project]
            result = pipeline.publish(service, layer, header, body)
            if result["status"] == "published":
                self.notify_head(service, result["revision"])
            elif result["status"] == "waiting":
                self.index.notify(project)
            return result
        ci = action in ("run", "scan")
        if action in POST and not ci:
            # No CORS; all mutations require a JS-only header and an authenticated
            # session nonce (except initial login).
            require(
                env.get("HTTP_X_ATLAS") == "1"
                and env.get("HTTP_SEC_FETCH_SITE", "same-origin") in ("same-origin", "none")
            )
        if action == "auth-providers":
            return {"providers": [{"id": k, "label": p.label} for k, p in self.providers.items()]}
        if action == "auth-start":
            return plugins.begin(self.state, self.providers, payload(env), headers)
        if action == "login":
            body = payload(env)
            name, password = body.get("name"), body.get("password")
            require(
                isinstance(name, str)
                and isinstance(password, str)
                and len(name) < 128
                and len(password) <= 256,
                "Проверьте имя и пароль",
                400,
            )
            try:
                token = self.state.login(name, password)
            except TimeoutError:
                raise Problem(429, "Слишком много попыток. Повторите через пять минут.") from None
            require(token, "Неверное имя или пароль", 401)
            self.set_cookie(headers, token)
            self.state.audit(name, "login")
            return {"ok": True}

        with self.state.db() as db:
            if ci:
                config = db.execute("SELECT * FROM projects WHERE id=?", (project,)).fetchone()
                header = env.get("HTTP_AUTHORIZATION", "")
                require(
                    header.startswith("Bearer ")
                    and config
                    and config["token"]
                    and hmac.compare_digest(config["token"], digest(header[7:])),
                    "Нет доступа CI",
                    401,
                )
                user, access = {"id": "CI"}, permissions("viewer")
            else:
                try:
                    jar = SimpleCookie(env.get("HTTP_COOKIE", ""))
                except CookieError:
                    jar = {}
                token = digest(jar[self.cookie].value) if self.cookie in jar else ""
                user = db.execute(
                    """SELECT users.id,email,csrf FROM sessions JOIN users ON sessions.user=users.id
                                  WHERE sessions.id=? AND expiry>?""",
                    (token, int(time.time())),
                ).fetchone()
                require(user, "Войдите в Atlas", 401)
                if action in POST:
                    nonce = env.get("HTTP_X_ATLAS_CSRF", "")
                    require(
                        nonce.isascii() and hmac.compare_digest(nonce, user["csrf"]), "Обновите сеанс", 403
                    )
                if action == "logout":
                    db.execute("DELETE FROM sessions WHERE id=?", (token,))
                    self.set_cookie(headers, "")
                    return {"ok": True}
                projects = self.state.access(db, user["id"], token)
                administrator = bool(
                    db.execute("SELECT user FROM administrators WHERE user=?", (user["id"],)).fetchone()
                )
                if action == "layer-status":
                    require(administrator)
                    with self.lock:
                        if project not in self.projects:
                            cfg = db.execute("SELECT * FROM projects WHERE id=?", (project,)).fetchone()
                            require(cfg, "Проект не найден", 404)
                            self.projects[project] = Project(self.state, cfg)
                        service = self.projects[project]
                    return service.execute(action, user, permissions("viewer"), "", query, {})
                if action in (
                    "layer-key",
                    "publisher",
                    "catalog",
                    "paths",
                    "repository",
                    "check-project",
                    "save-project",
                ):
                    require(administrator)
                    with self.catalog_lock:
                        if action == "publisher":
                            return {
                                "text": Path(__file__).with_name("publish.py").read_text(encoding="utf-8")
                            }
                        if action == "layer-key":
                            body = payload(env)
                            pid = catalog.identity(body.get("project"))
                            with self.updating(pid):
                                return pipeline.issue(self.state, body, user["id"])
                        if action == "catalog":
                            return catalog.listing(self.state)
                        if action == "paths":
                            legacy = db.execute("SELECT * FROM projects WHERE id=?", (project,)).fetchone()
                            require(legacy, "Проект не найден", 404)
                            with self.lock:
                                service = self.projects.setdefault(
                                    project, self.projects.get(project) or Project(self.state, legacy)
                                )
                            with service.lock:
                                if service.spec:
                                    return {
                                        "layers": {
                                            k: {field: v for field, v in p.items() if field != "channel"}
                                            for k, p in service.spec["layers"].items()
                                        }
                                    }
                                service.repo.refresh()
                                return {"layers": catalog.legacy_layers(legacy, service.repo)}
                        body = payload(env)
                        if action == "repository":
                            result = catalog.save_repo(self.state, body)
                            if body.get("edit"):
                                with self.lock:
                                    affected = [
                                        p
                                        for p, service in self.projects.items()
                                        if result["id"] in service.connections
                                    ]
                                for pid in affected:
                                    with self.updating(pid):
                                        pass
                        elif action == "check-project":
                            return catalog.prepare(self.state, body, user["id"], False)
                        else:
                            result = catalog.prepare(self.state, body, user["id"], True, self.updating)
                        self.state.audit(user["id"], action, result["id"])
                        return result
                if action == "session":
                    return {
                        "user": user["id"],
                        "csrf": user["csrf"],
                        "administrator": administrator,
                        "projects": [{k: p[k] for k in ("id", "title", "base")} for p in projects],
                    }
                if not is_directory:
                    config = next((p for p in projects if p["id"] == project), None)
                    require(config)
                    access = config["rights"]

        if is_directory:
            result = self.catalog_api(action, env, query, projects)
        else:
            if action == "lens":
                require(any(access[key] != "none" for key in ("code", "tests")))
            service = self.service(project, config["token"] if ci else None)
            result = service.execute(action, user, access, branch, query, payload(env) if action in POST else {})
            if action == "commit":
                self.index.notify(project)
            elif action in ("workspace", "head") and (branch or config["base"]) == config["base"]:
                # A session may see an external push before the next background poll.
                head = result.get("source", {}).get("head") if action == "workspace" else result["revision"]
                self.notify_head(service, head)
        if is_directory or action == "lens":
            # A cold scan can outlive a session or concurrent grant change.
            # Never keep a database transaction open across repository I/O.
            with self.state.db() as db:
                active = db.execute("SELECT 1 FROM sessions WHERE id=? AND user=? AND expiry>?",
                                    (token, user["id"], int(time.time()))).fetchone()
                require(active and self.state.access(db, user["id"], token) == projects,
                        "Доступ изменился. Обновите страницу.")
        return result


def create_app():
    os.umask(0o077)
    if os.getenv("ATLAS_LOCAL_DEMO") == os.getenv("ATLAS_HTTP_LOCAL") == "1":
        from .demo_update import recover, service_lock

        folder = home()
        folder.mkdir(mode=0o700, parents=True, exist_ok=True)
        lock = service_lock(folder, exclusive=False)
        try:
            state = Store(folder)
            recover(state)
            app = App(state, secure=False)
            # Stop the indexer before releasing the demo updater's shared lease.
            app._demo_lock = ExitStack()
            app._demo_lock.callback(lock.close)
            app._demo_lock.callback(app.index.close)
            app.index.start()
            return app
        except BaseException:
            lock.close()
            raise
    app = App(Store(home()), secure=os.getenv("ATLAS_HTTP_LOCAL") != "1")
    app.index.start()
    return app
