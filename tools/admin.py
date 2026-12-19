"""Operator CLI, user accounts and persistent configuration for one Atlas installation."""

import argparse
import getpass
import hashlib
import hmac
import json
import os
import re
import secrets
import sqlite3
import time
from contextlib import closing, contextmanager
from pathlib import Path, PurePosixPath

ROLES = {
    "viewer": "read,read,read",
    "analyst": "edit,read,read",
    "developer": "read,edit,read",
    "qa": "read,read,edit",
    "owner": "edit,edit,edit",
    "guest": "read,none,none",
}
LAYERS = ("analysis", "code", "tests")
SCHEMA = """
CREATE TABLE IF NOT EXISTS repositories (
    id TEXT PRIMARY KEY, remote TEXT NOT NULL, base TEXT NOT NULL, web TEXT NOT NULL,
    provider TEXT NOT NULL, enabled INTEGER NOT NULL DEFAULT 1);
CREATE TABLE IF NOT EXISTS administrators (user TEXT PRIMARY KEY REFERENCES users(id));
CREATE TABLE IF NOT EXISTS layouts (
    project TEXT PRIMARY KEY REFERENCES projects(id), spec TEXT NOT NULL, version TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS layer_keys (
    project TEXT REFERENCES projects(id), layer TEXT, channel TEXT, token TEXT NOT NULL,
    PRIMARY KEY(project,layer));
CREATE TABLE IF NOT EXISTS publications (
    channel TEXT, sha TEXT, sequence INTEGER NOT NULL, created INTEGER NOT NULL, files TEXT NOT NULL,
    PRIMARY KEY(channel,sha), UNIQUE(channel,sequence));
CREATE TABLE IF NOT EXISTS snapshots (
    project TEXT, version TEXT, branch TEXT, ref TEXT, heads TEXT, created INTEGER,
    PRIMARY KEY(project,version,branch,ref));
CREATE TABLE IF NOT EXISTS projects (
    id TEXT PRIMARY KEY, title TEXT NOT NULL, remote TEXT NOT NULL, root TEXT NOT NULL,
    base TEXT NOT NULL, code TEXT NOT NULL, tests TEXT NOT NULL, token TEXT);
CREATE TABLE IF NOT EXISTS catalog_index (
    project TEXT PRIMARY KEY REFERENCES projects(id) ON DELETE CASCADE,
    signature TEXT NOT NULL, state TEXT NOT NULL, revision TEXT, updated TEXT,
    code TEXT NOT NULL DEFAULT '[]', tests TEXT NOT NULL DEFAULT '[]', both TEXT NOT NULL DEFAULT '[]');
CREATE TABLE IF NOT EXISTS catalog_services (
    id INTEGER PRIMARY KEY, project TEXT NOT NULL REFERENCES catalog_index(project) ON DELETE CASCADE,
    mask TEXT NOT NULL, ordinal INTEGER NOT NULL, summary TEXT NOT NULL,
    UNIQUE(project,mask,ordinal));
CREATE TABLE IF NOT EXISTS catalog_packages (
    service INTEGER NOT NULL REFERENCES catalog_services(id) ON DELETE CASCADE,
    ordinal INTEGER NOT NULL, name TEXT NOT NULL, version TEXT NOT NULL,
    test INTEGER NOT NULL, data TEXT NOT NULL, PRIMARY KEY(service,ordinal)) WITHOUT ROWID;
CREATE INDEX IF NOT EXISTS catalog_package_lookup ON catalog_packages(service,name,version,test);
CREATE INDEX IF NOT EXISTS catalog_version_lookup ON catalog_packages(service,version,test);
CREATE TABLE IF NOT EXISTS catalog_imports (
    service INTEGER NOT NULL REFERENCES catalog_services(id) ON DELETE CASCADE,
    source INTEGER NOT NULL, data TEXT NOT NULL, PRIMARY KEY(service,source)) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS users (
    id TEXT PRIMARY KEY, password TEXT NOT NULL, email TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS external_identities (
    identity TEXT PRIMARY KEY, user TEXT NOT NULL UNIQUE REFERENCES users(id));
CREATE TABLE IF NOT EXISTS grants (
    user TEXT REFERENCES users(id), project TEXT REFERENCES projects(id),
    rights TEXT NOT NULL, PRIMARY KEY(user, project));
CREATE TABLE IF NOT EXISTS sessions (
    id TEXT PRIMARY KEY, user TEXT REFERENCES users(id), csrf TEXT, expiry INTEGER);
CREATE TABLE IF NOT EXISTS plugin_sessions (
    id TEXT PRIMARY KEY REFERENCES sessions(id) ON DELETE CASCADE, provider TEXT NOT NULL, stamp TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS session_grants (
    session TEXT REFERENCES plugin_sessions(id) ON DELETE CASCADE, project TEXT REFERENCES projects(id),
    rights TEXT NOT NULL, PRIMARY KEY(session, project));
CREATE TABLE IF NOT EXISTS auth_flows (
    relay TEXT PRIMARY KEY, browser TEXT NOT NULL, provider TEXT NOT NULL, stamp TEXT NOT NULL,
    request_id TEXT NOT NULL, target TEXT NOT NULL, expiry INTEGER NOT NULL);
CREATE INDEX IF NOT EXISTS flow_expiry ON auth_flows(expiry);
CREATE TABLE IF NOT EXISTS attempts (account TEXT PRIMARY KEY, started INTEGER, count INTEGER);
CREATE TABLE IF NOT EXISTS drafts (
    user TEXT, project TEXT, branch TEXT, payload TEXT NOT NULL, PRIMARY KEY(user, project, branch));
CREATE TABLE IF NOT EXISTS runs (
    id INTEGER PRIMARY KEY, project TEXT, revision TEXT, payload TEXT NOT NULL,
    received INTEGER NOT NULL);
CREATE INDEX IF NOT EXISTS by_version ON runs(project,revision,id);
CREATE TABLE IF NOT EXISTS scans (
    project TEXT, revision TEXT, layer TEXT, created INTEGER NOT NULL, payload TEXT NOT NULL,
    PRIMARY KEY(project,revision,layer));
CREATE TABLE IF NOT EXISTS scan_decisions (
    project TEXT, revision TEXT, layer TEXT, finding TEXT, fingerprint TEXT NOT NULL,
    action TEXT NOT NULL, reason TEXT NOT NULL, author TEXT NOT NULL, created INTEGER NOT NULL,
    version TEXT NOT NULL, PRIMARY KEY(project,revision,layer,finding),
    FOREIGN KEY(project,revision,layer) REFERENCES scans(project,revision,layer));
CREATE TABLE IF NOT EXISTS evidence (
    project TEXT, revision TEXT, payload TEXT NOT NULL, PRIMARY KEY(project,revision));
CREATE TABLE IF NOT EXISTS audit (
    id INTEGER PRIMARY KEY, created INTEGER, user TEXT, action TEXT, project TEXT,
    branch TEXT, revision TEXT);
"""


def home():
    return Path(os.getenv("ATLAS_HOME", ".atlas-data")).resolve()


def key(value):
    if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_-]{0,62}", value):
        raise ValueError("ID должен начинаться с буквы или цифры и содержать только A–Z, a–z, 0–9, _ или -")
    return value


def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


def password_hash(password, salt=None):
    salt = salt or secrets.token_hex(16)
    return salt + "$" + hashlib.pbkdf2_hmac("sha256", password.encode(), salt.encode(), 600000).hex()


def permissions(value):
    parts = ROLES.get(value, value).split(",")
    if len(parts) != 3 or parts[0] == "none" or set(parts) - {"none", "read", "edit"}:
        raise ValueError("Нужны права analysis,code,tests. Доступ к аналитике обязателен.")
    return dict(zip(LAYERS, parts))


def merge_permissions(first, second):
    if not first or not second:
        return first or second
    order = ("none", "read", "edit")
    return {layer: max(first[layer], second[layer], key=order.index) for layer in LAYERS}


class Store:
    def __init__(self, path):
        self.home = Path(path)
        self.home.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.file = self.home / "atlas.sqlite"
        value = os.getenv("ATLAS_RUN_RETENTION_DAYS", "30")
        if not re.fullmatch("[0-9]{1,4}", value) or not 1 <= int(value) <= 3650:
            raise ValueError("ATLAS_RUN_RETENTION_DAYS должно быть от 1 до 3650")
        self.run_retention = int(value) * 86400
        with self.db() as db:
            db.execute("PRAGMA journal_mode=WAL")
            db.executescript(SCHEMA)
            db.execute("BEGIN IMMEDIATE")
            if "received" not in {row["name"] for row in db.execute("PRAGMA table_info(runs)")}:
                # Legacy reports have no trusted receipt time. Start their full
                # retention window at migration, independent of the CI clock.
                db.execute("ALTER TABLE runs ADD COLUMN received INTEGER")
                db.execute("UPDATE runs SET received=? WHERE received IS NULL", (int(time.time()),))
            db.execute("CREATE INDEX IF NOT EXISTS by_receipt ON runs(received)")
            self.prune_runs(db)
            from .catalog import defaults

            for row in db.execute(
                """SELECT id,remote,base FROM projects WHERE id NOT IN
                    (SELECT id FROM repositories) AND id NOT IN (SELECT project FROM layouts)"""
            ).fetchall():
                db.execute(
                    "INSERT OR IGNORE INTO repositories VALUES(?,?,?,?,?,1)",
                    (*row, *defaults(row["remote"])),
                )

    @contextmanager
    def db(self):
        db = sqlite3.connect(self.file, timeout=10)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys=ON")
        try:
            with db:
                yield db
        finally:
            db.close()

    def run_cutoff(self):
        return int(time.time()) - self.run_retention

    def prune_runs(self, db):
        db.execute("DELETE FROM runs WHERE received<=?", (self.run_cutoff(),))

    def audit(self, user, action, project="", branch="", revision=""):
        with self.db() as db:
            db.execute(
                "INSERT INTO audit VALUES(NULL,?,?,?,?,?,?)",
                (int(time.time()), user, action, project, branch, revision),
            )

    def account(self, name, password, email):
        key(name)
        if not re.fullmatch(r"[^@<>\s]+@[^@<>\s]+", email) or len(email) > 254 or not email.isprintable():
            raise ValueError("Нужен корректный email автора коммита")
        if not 12 <= len(password) <= 256:
            raise ValueError("Длина пароля от 12 до 256 символов")
        hashed = password_hash(password)
        with self.db() as db:
            db.execute("BEGIN IMMEDIATE")
            if db.execute("SELECT 1 FROM external_identities WHERE user=?", (name,)).fetchone():
                raise ValueError("Нельзя назначить пароль внешней учётной записи")
            db.execute(
                """INSERT INTO users VALUES(?,?,?) ON CONFLICT(id)
                DO UPDATE SET password=excluded.password,email=excluded.email""",
                (name, hashed, email),
            )
            db.execute("DELETE FROM sessions WHERE user=?", (name,))
            db.execute("DELETE FROM attempts WHERE account=?", (name,))

    def login(self, name, password):
        now = int(time.time())
        with self.db() as db:
            db.execute("DELETE FROM sessions WHERE expiry<=?", (now,))
            db.execute("DELETE FROM attempts WHERE started<?", (now - 300,))
            row = db.execute("SELECT * FROM users WHERE id=?", (name,)).fetchone()
            account = name if row else "*"
            db.execute(
                """INSERT INTO attempts VALUES(?,?,1)
                ON CONFLICT(account) DO UPDATE SET count=count+1""",
                (account, now),
            )
            count = db.execute("SELECT count FROM attempts WHERE account=?", (account,)).fetchone()[0]
        if count > 10:
            raise TimeoutError
        expected = row["password"] if row else "f" * 32 + "$" + "0" * 64
        if not hmac.compare_digest(expected, password_hash(password, expected.split("$")[0])) or not row:
            return None
        session, csrf = secrets.token_urlsafe(32), secrets.token_urlsafe(24)
        with self.db() as db:
            db.execute("DELETE FROM attempts WHERE account=?", (account,))
            db.execute(
                """INSERT INTO sessions SELECT ?,id,?,? FROM users
                WHERE id=? AND password=?""",
                (digest(session), csrf, now + 28800, name, expected),
            )
        return session

    def plugin_session(self, name, provider, stamp, *, identity=None, grants=None):
        """Serialize provisioning, session replacement and grants in one transaction."""
        now = int(time.time())
        token = secrets.token_urlsafe(32)
        session = digest(token)
        with self.db() as db:
            db.execute("BEGIN IMMEDIATE")
            db.execute("DELETE FROM sessions WHERE expiry<=?", (now,))
            if identity:
                linked = db.execute("SELECT user FROM external_identities WHERE identity=?", (identity,)).fetchone()
                if linked:
                    name = linked["user"]
                else:
                    name = "ext-" + identity[:32]
                    # A matching short ID alone is never proof of ownership. '!' cannot match a password hash.
                    if not db.execute("INSERT INTO users VALUES(?, '!', ?) ON CONFLICT(id) DO NOTHING",
                                      (name, name + "@users.invalid")).rowcount:
                        return None
                    db.execute("INSERT INTO external_identities VALUES(?,?)", (identity, name))
                    db.execute("INSERT INTO audit VALUES(NULL,?,?,?,'','','')", (now, name, "provision:" + provider))
            elif not db.execute(
                """SELECT 1 FROM users WHERE id=? AND NOT EXISTS
                   (SELECT 1 FROM external_identities WHERE user=users.id)""", (name,)
            ).fetchone():
                return None
            if grants is not None:
                # Empty membership must revoke the previous snapshot too.
                db.execute("""DELETE FROM sessions WHERE user=? AND id IN
                              (SELECT id FROM plugin_sessions WHERE provider=?)""", (name, provider))
            db.execute("INSERT INTO sessions VALUES(?,?,?,?)", (session, name, secrets.token_urlsafe(24), now + 28800))
            db.execute("INSERT INTO plugin_sessions VALUES(?,?,?)", (session, provider, stamp))
            for project, rights in (grants or {}).items():
                if db.execute("INSERT INTO session_grants SELECT ?,id,? FROM projects WHERE id=?",
                              (session, json.dumps(rights), project)).rowcount:
                    db.execute("INSERT INTO audit VALUES(NULL,?,?,?,?,'',?)",
                               (now, name, "groups:" + provider, project, ",".join(rights[k] for k in LAYERS)))
            db.execute("INSERT INTO audit VALUES(NULL,?,?,?,'','','')", (now, name, "login:" + provider))
        return token

    def access(self, db, user, token):
        """Use the same effective rights for discovery and every project operation."""
        rows = db.execute(
            """SELECT p.id,p.title,p.base,g.rights AS direct,s.rights AS inherited
               FROM sessions a CROSS JOIN projects p
               LEFT JOIN grants g ON g.user=a.user AND g.project=p.id
               LEFT JOIN session_grants s ON s.session=a.id AND s.project=p.id
               WHERE a.user=? AND a.id=? AND a.expiry>? AND (g.project IS NOT NULL OR s.project IS NOT NULL)
               ORDER BY p.title,p.id""",
            (user, token, int(time.time())),
        )
        return [dict(id=row["id"], title=row["title"], base=row["base"],
                     rights=merge_permissions(json.loads(row["direct"] or "null"),
                                              json.loads(row["inherited"] or "null"))) for row in rows]

    def revoke_plugins(self, providers):
        """On restart revoke only sessions and challenges whose trusted configuration changed."""
        with self.db() as db:
            db.execute("DELETE FROM auth_flows WHERE expiry<=?", (int(time.time()),))
            old = db.execute("SELECT provider,stamp FROM plugin_sessions UNION SELECT provider,stamp FROM auth_flows")
            for name, stamp in old.fetchall():
                if name not in providers or providers[name].stamp != stamp:
                    db.execute(
                        "DELETE FROM sessions WHERE id IN (SELECT id FROM plugin_sessions WHERE provider=? AND stamp=?)",
                        (name, stamp),
                    )
                    db.execute("DELETE FROM auth_flows WHERE provider=? AND stamp=?", (name, stamp))

    def grant(self, name, project, role):
        with self.db() as db:
            if role == "revoke":
                db.execute("DELETE FROM grants WHERE user=? AND project=?", (name, project))
            else:
                rights = json.dumps(permissions(role))
                db.execute("INSERT OR REPLACE INTO grants VALUES(?,?,?)", (name, project, rights))
            db.execute("DELETE FROM sessions WHERE user=?", (name,))
        self.audit(name, "access:" + role, project)

    def admin(self, name, enabled=True):
        with self.db() as db:
            if enabled:
                db.execute("INSERT OR IGNORE INTO administrators VALUES(?)", (name,))
            else:
                db.execute("DELETE FROM administrators WHERE user=?", (name,))
            db.execute("DELETE FROM sessions WHERE user=?", (name,))
        self.audit(name, "administrator" if enabled else "remove-administrator")

    def register(self, project, remote, root, base, title="", code="", tests=""):
        key(project)

        def directory(raw):
            if not raw or any(not part or part.startswith(".") for part in raw.split("/")) or "\\" in raw:
                raise ValueError("Нужны относительные подкаталоги Git без скрытых компонентов")
            return str(PurePosixPath(raw))

        for value in (code, tests):
            for d in value.split(",") if value else []:
                directory(d)
        root = directory(root) if root not in ("", ".") else ""
        with self.db() as db:
            from .catalog import defaults

            db.execute(
                "INSERT INTO repositories VALUES(?,?,?,?,?,1)", (project, remote, base, *defaults(remote))
            )
            db.execute(
                "INSERT INTO projects VALUES(?,?,?,?,?,?,?,NULL)",
                (project, title or project, remote, root, base, code, tests),
            )


def main():
    os.umask(0o077)
    cli = argparse.ArgumentParser(description="Администрирование Atlas. Каталог задаётся через ATLAS_HOME.")
    sub = cli.add_subparsers(dest="command", required=True)
    p = sub.add_parser("user", help="Создать учётную запись или сменить пароль")
    p.add_argument("name")
    p.add_argument("--email", required=True)
    p = sub.add_parser("project", help="Подключить доверенный репозиторий")
    p.add_argument("id")
    p.add_argument("remote")
    p.add_argument("--title", default="")
    p.add_argument("--root", default="atlas")
    p.add_argument("--base", default="main")
    p.add_argument("--code", default="", help="Разрешённые каталоги исходников через запятую")
    p.add_argument("--tests", default="", help="Разрешённые каталоги тестов через запятую")
    p = sub.add_parser("administrator", help="Управление каталогом репозиториев и проектов")
    p.add_argument("name")
    p.add_argument("--revoke", action="store_true")
    p = sub.add_parser("repository", help="Разрешить репозиторий для подключения слоёв")
    p.add_argument("id")
    p.add_argument("remote")
    p.add_argument("--base", default="main")
    p.add_argument("--web", help="Адрес проекта на GitHub или GitLab")
    p.add_argument("--provider", choices=("github", "gitlab"))
    p = sub.add_parser("grant")
    p.add_argument("user")
    p.add_argument("project")
    p.add_argument("role", help="viewer, analyst, developer, qa, guest, owner, revoke либо read,edit,none")
    p = sub.add_parser("ci-token", help="Выпустить новый ключ загрузки отчётов")
    p.add_argument("project")
    p.add_argument("--revoke", action="store_true")
    sub.add_parser("list")
    sub.add_parser("audit")
    p = sub.add_parser("backup")
    p.add_argument("destination")
    a = cli.parse_args()
    state = Store(home())
    try:
        if a.command == "user":
            password = getpass.getpass("Пароль (от 12 символов): ")
            if password != getpass.getpass("Повторите пароль: "):
                cli.error("Пароли не совпадают")
            state.account(a.name, password, a.email)
        elif a.command == "administrator":
            state.admin(a.name, not a.revoke)
        elif a.command == "repository":
            from .catalog import save_repo, defaults
            from .repo import RepoError

            web, provider = defaults(a.remote)
            try:
                save_repo(
                    state,
                    {
                        "id": a.id,
                        "base": a.base,
                        "remote": a.remote,
                        "web": a.web or web,
                        "provider": a.provider or provider,
                    },
                    local=True,
                )
            except RepoError as exc:
                cli.error(str(exc))
        elif a.command == "project":
            from .repo import Repo, RepoError
            from .service import parse_files
            from tempfile import TemporaryDirectory

            with state.db() as db:
                if db.execute("SELECT id FROM projects WHERE id=?", (a.id,)).fetchone():
                    cli.error("Этот проект уже подключён")
            key(a.id)
            cache = state.home / "cache" / a.id
            cache.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            try:
                # A mistyped URL must not reserve the project ID on disk.
                with TemporaryDirectory(dir=cache.parent) as temp:
                    repo = Repo(Path(temp), a.remote, a.root, a.base)
                    repo.refresh()
                    revision = repo.branches().get(a.base)
                    if not revision:
                        cli.error("Нет указанной основной ветки")
                    data, _ = parse_files(repo.files(revision))
                    if not cache.exists():
                        Path(temp).rename(cache)
            except RepoError as exc:
                cli.error(str(exc))
            state.register(
                a.id, a.remote, a.root, a.base, a.title or data["product"]["title"], a.code, a.tests
            )
            print(a.id, data["product"]["title"], revision)
        elif a.command == "grant":
            state.grant(a.user, a.project, a.role)
        elif a.command == "ci-token":
            token = secrets.token_urlsafe(36)
            with state.db() as db:
                if not db.execute(
                    "UPDATE projects SET token=? WHERE id=?",
                    (None if a.revoke else digest(token), a.project),
                ).rowcount:
                    cli.error("Проект не найден")
            if not a.revoke:
                print(token)
        elif a.command == "backup":
            path = Path(a.destination)
            path.touch(mode=0o600, exist_ok=False)
            # Close the WAL before reporting a complete, standalone backup.
            with state.db() as db, closing(sqlite3.connect(path)) as dest, dest:
                db.backup(dest)
                dest.execute("DELETE FROM auth_flows")
                dest.execute("DELETE FROM session_grants")
                dest.execute("DELETE FROM plugin_sessions")
                dest.execute("DELETE FROM sessions")
        else:
            with state.db() as db:
                queries = (
                    ["SELECT * FROM audit ORDER BY id DESC LIMIT 100"]
                    if a.command == "audit"
                    else [
                        "SELECT id,base,web,provider,enabled FROM repositories",
                        "SELECT * FROM administrators",
                        "SELECT id,title,base,root FROM projects",
                        "SELECT id,email FROM users",
                        "SELECT * FROM grants",
                    ]
                )
                for sql in queries:
                    for row in db.execute(sql):
                        print(dict(row))
    except (ValueError, sqlite3.IntegrityError, OSError) as exc:
        cli.error(str(exc))


if __name__ == "__main__":
    main()
