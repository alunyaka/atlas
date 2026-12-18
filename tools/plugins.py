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

from .admin import ROLES, digest, key, merge_permissions, permissions
from .service import Problem, require


FLOW = "__Host-atlas-flow"
TTL = 300
ERROR = "/?auth_error=1"


@dataclass(frozen=True)
class Identity:
    """Verified, issuer-scoped identity. Only include groups from the same trusted assertion."""
    subject: str
    issuer: str
    groups: tuple[str, ...] = ()


@dataclass(frozen=True)
class AuthProvider:
    label: str
    users: dict
    stamp: str
    handler: object
    auto_provision: bool
    group_grants: dict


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


def _identifier(value, limit=512):
    return _text(value, limit) and value == value.strip()


def _group_rules(rules):
    if not isinstance(rules, dict):
        raise ValueError
    for group, projects in rules.items():
        if not _identifier(group) or not isinstance(projects, dict) or not projects:
            raise ValueError
        for project, role in projects.items():
            key(project)
            if role not in ROLES:
                raise ValueError
    return rules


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
            required = {"id", "module", "label", "settings"}
            if not required <= entry.keys() <= required | {"users", "auto_provision", "group_grants"}:
                raise ValueError
            auto = entry.get("auto_provision", False)
            if type(auto) is not bool or not auto and "users" not in entry:
                raise ValueError
            rules = _group_rules(entry.get("group_grants", {}))
            name, label, users = entry["id"], entry["label"], entry.get("users", {})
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
            providers[name] = AuthProvider(label, users, stamp, api.handler, auto, rules)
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


def _resolve(name, provider, result):
    """Allow legacy subjects for explicit mappings only. Never infer links from an email or login."""
    if _text(result, 512):
        return provider.users.get(result), None, {}
    if (not isinstance(result, Identity) or not _identifier(result.subject)
            or not _identifier(result.issuer, 2048) or not isinstance(result.groups, tuple)
            or len(result.groups) > 256 or not all(_identifier(g) for g in result.groups)):
        raise ValueError
    user = provider.users.get(result.subject)
    identity = None
    if not user and provider.auto_provision:
        identity = digest(json.dumps([name, result.issuer, result.subject]))
    rights = {}
    for group in result.groups:
        for project, role in provider.group_grants.get(group, {}).items():
            rights[project] = merge_permissions(rights.get(project), permissions(role))
    return user, identity, rights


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
        result = provider.handler.verify(fields, row["request_id"])
        user, identity, rights = _resolve(name, provider, result)
    except Exception:
        return ERROR, None
    if not user and not identity:
        return ERROR, None
    token = state.plugin_session(user, name, provider.stamp, identity=identity,
                                 grants=rights if provider.group_grants else None)
    return (row["target"], token) if token else (ERROR, None)
