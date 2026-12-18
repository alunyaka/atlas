"""Server-side extension API. Only an operator can select trusted, installed Python modules."""

from dataclasses import dataclass
from http.cookies import SimpleCookie
import importlib
import json
import os
from pathlib import Path
import re
import secrets
import time
from urllib.parse import parse_qsl, urlsplit

from .admin import digest, key
from .service import Problem, require


FLOW = "__Host-atlas-flow"
TTL = 300
ERROR = "/?auth_error=1"


@dataclass(frozen=True)
class AuthProvider:
    label: str
    users: dict
    stamp: str
    handler: object


class PluginAPI:
    """One registration per configured instance. Plugins have the process's full privileges."""

    def __init__(self, name):
        self.id = name
        self.callback_path = f"/auth/{name}/callback"
        self.metadata_path = f"/auth/{name}/metadata"
        self.handler = None

    def auth(self, provider):
        if self.handler is not None or not all(callable(getattr(provider, m, None)) for m in ("begin", "verify")):
            raise ValueError("Invalid auth provider")
        if hasattr(provider, "metadata") and not callable(provider.metadata):
            raise ValueError("Invalid metadata hook")
        self.handler = provider


def _unique(pairs):
    values = dict(pairs)
    if len(values) != len(pairs):
        raise ValueError("Duplicate field")
    return values


def _text(value, limit):
    return isinstance(value, str) and 0 < len(value) <= limit and value.isprintable()


def load_plugins(state, secure):
    path = os.environ.get("ATLAS_PLUGINS_FILE")
    if path is None:
        return {}
    if not secure or os.getenv("ATLAS_LOCAL_DEMO") == "1" or os.getenv("ATLAS_HTTP_LOCAL") == "1":
        raise ValueError("Плагины входа требуют защищённой установки Atlas.")
    try:
        config = Path(path).resolve(strict=True)
        if (not Path(path).is_absolute() or config.is_relative_to(state.home.resolve())
                or config.is_relative_to(Path(__file__).resolve().parents[1])):
            raise ValueError
        doc = json.loads(config.read_text(encoding="utf-8"), object_pairs_hook=_unique)
        if (set(doc) != {"version", "plugins"} or type(doc["version"]) is not int
                or doc["version"] != 1 or not isinstance(doc["plugins"], list)):
            raise ValueError
        providers = {}
        for entry in doc["plugins"]:
            if set(entry) != {"id", "module", "label", "settings", "users"}:
                raise ValueError
            name, label, users = entry["id"], entry["label"], entry["users"]
            if (not re.fullmatch("[a-z][a-z0-9_-]{0,39}", name) or name in providers
                    or not _text(label, 80) or label.strip() != label or not isinstance(users, dict)
                    or not isinstance(entry["settings"], dict)
                    or not all(part.isidentifier() for part in entry["module"].split("."))):
                raise ValueError
            for subject, user in users.items():
                if not _text(subject, 512):
                    raise ValueError
                key(user)
            stamp = digest(json.dumps(entry, sort_keys=True, allow_nan=False))
            module = importlib.import_module(entry["module"])
            if type(module.ATLAS_PLUGIN_API) is not int or module.ATLAS_PLUGIN_API != 1:
                raise ValueError
            api = PluginAPI(name)
            module.register(api, entry["settings"])
            if api.handler is None:
                raise ValueError
            providers[name] = AuthProvider(label, users, stamp, api.handler)
        return providers
    except Exception:
        # A third-party exception may include private configuration or certificate material.
        raise ValueError("Проверьте файл ATLAS_PLUGINS_FILE, API и настройки установленных плагинов.") from None


def metadata(provider):
    require(hasattr(provider.handler, "metadata"), "Метаданные недоступны", 404)
    try:
        xml = provider.handler.metadata()
        if isinstance(xml, bytes) and xml:
            return xml
    except Exception:
        pass
    raise Problem(502, "Метаданные недоступны")


def begin(state, providers, body, headers):
    name = body.get("provider")
    require(isinstance(name, str) and name in providers, "Способ входа недоступен", 404)
    provider = providers[name]
    target = body.get("return_to", "/")
    require(isinstance(target, str) and len(target) <= 4096 and target.isascii()
            and target.isprintable() and (target == "/" or target.startswith(("/?", "/#"))),
            "Недопустимый адрес возврата", 400)
    relay, browser = secrets.token_urlsafe(32), secrets.token_urlsafe(32)
    try:
        url, request_id = provider.handler.begin(relay)
        parsed = urlsplit(url)
        if (not url.startswith("https://") or not parsed.hostname or parsed.username is not None
                or not _text(url, 16384) or "\\" in url or not _text(request_id, 1024)):
            raise ValueError
    except Exception:
        raise Problem(502, "Способ входа временно недоступен") from None
    now = int(time.time())
    with state.db() as db:
        db.execute("DELETE FROM auth_flows WHERE expiry<=?", (now,))
        db.execute("INSERT INTO auth_flows VALUES(?,?,?,?,?,?,?)", (
            digest(relay), digest(browser), name, provider.stamp, request_id, target, now + TTL,
        ))
    # The provider returns via cross-site POST. Only the temporary binding needs SameSite=None.
    headers.append(("Set-Cookie", f"{FLOW}={browser}; Path=/; HttpOnly; Secure; SameSite=None; Max-Age={TTL}"))
    return {"url": url}


def _form(env):
    size = int(env.get("CONTENT_LENGTH") or 0)
    if (not 0 < size <= 1024 * 1024 or
            env.get("CONTENT_TYPE", "").partition(";")[0].strip().lower() != "application/x-www-form-urlencoded"):
        raise ValueError
    raw = env["wsgi.input"].read(size)
    if len(raw) != size or re.search(rb"%(?![0-9a-fA-F]{2})", raw):
        raise ValueError
    return _unique(parse_qsl(raw.decode(), keep_blank_values=True, strict_parsing=True, errors="strict",
                             max_num_fields=32))


def finish(state, name, provider, env):
    """Consume a pending login before verification, including on rejected assertions."""
    try:
        fields = _form(env)
        browser = SimpleCookie(env.get("HTTP_COOKIE", ""))[FLOW].value
        relay = fields["RelayState"]
    except Exception:
        return ERROR, None
    with state.db() as db:
        db.execute("BEGIN IMMEDIATE")
        row = db.execute(
            "SELECT * FROM auth_flows WHERE relay=? AND browser=? AND provider=? AND stamp=? AND expiry>?",
            (digest(relay), digest(browser), name, provider.stamp, int(time.time())),
        ).fetchone()
        if not row:
            return ERROR, None
        db.execute("DELETE FROM auth_flows WHERE relay=?", (row["relay"],))
    try:
        subject = provider.handler.verify(fields, row["request_id"])
        user = provider.users.get(subject) if _text(subject, 512) else None
    except Exception:
        return ERROR, None
    token = state.plugin_session(user, name, provider.stamp) if user else None
    return (row["target"], token) if token else (ERROR, None)
