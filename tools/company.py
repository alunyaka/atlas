"""Atlas multi-user WSGI app. Use one threaded process per data directory."""

import hmac
import json
import logging
import os
import threading
import time
from http import HTTPStatus
from http.cookies import CookieError, SimpleCookie
from urllib.parse import parse_qs

from .admin import Store, digest, home, permissions
from .repo import Conflict, RepoError
from .service import Problem, Project, require
from .web import static_file

POST = {"login", "logout", "create", "commit", "validate", "draft", "run"}
GET = {"session", "workspace", "head", "history", "diff", "file", "files"}
LOG = logging.getLogger("atlas")
LIMIT = 16 * 1024 * 1024
HEADERS = [
    ("Cache-Control", "private, no-store"),
    ("X-Content-Type-Options", "nosniff"),
    (
        "Content-Security-Policy",
        "default-src 'self'; style-src 'self' 'unsafe-inline'; object-src 'none'; "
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
        self.secure = secure
        self.cookie = "__Host-atlas" if secure else "atlas_local"
        self.projects = {}
        self.lock = threading.Lock()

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
            elif path.startswith("/api/"):
                action = path[5:]
                require(action in POST | GET, "Неизвестный метод", 404)
                require(method == ("POST" if action in POST else "GET"), "Метод не поддерживается", 405)
                data = self.api(action, env, headers)
            else:
                require(method in ("GET", "HEAD"), "Метод не поддерживается", 405)
                resource = static_file(path)
                require(resource, "Страница не найдена", 404)
                kind, data = resource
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

    def api(self, action, env, headers):
        try:
            args = parse_qs(env.get("QUERY_STRING", ""), max_num_fields=20)
            query = {k: v[0] for k, v in args.items()}
        except ValueError:
            raise Problem(400, "Некорректные параметры") from None
        project = query.get("project", "")
        branch = query.get("branch", "")
        ci = action == "run"
        if action in POST and not ci:
            # No CORS; all mutations require a JS-only header and an authenticated
            # session nonce (except initial login).
            require(
                env.get("HTTP_X_ATLAS") == "1"
                and env.get("HTTP_SEC_FETCH_SITE", "same-origin") in ("same-origin", "none")
            )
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
                projects = db.execute(
                    """SELECT projects.*,grants.rights FROM grants JOIN projects
                    ON grants.project=projects.id WHERE grants.user=? ORDER BY title,id""",
                    (user["id"],),
                ).fetchall()
                if action == "session":
                    return {
                        "user": user["id"],
                        "csrf": user["csrf"],
                        "projects": [{k: p[k] for k in ("id", "title", "base")} for p in projects],
                    }
                config = next((p for p in projects if p["id"] == project), None)
                require(config)
                access = json.loads(config["rights"])

        with self.lock:
            if project not in self.projects:
                self.projects[project] = Project(self.state, config)
        return self.projects[project].execute(
            action, user, access, branch, query, payload(env) if action in POST else {}
        )


def create_app():
    os.umask(0o077)
    return App(Store(home()), secure=os.getenv("ATLAS_HTTP_LOCAL") != "1")
