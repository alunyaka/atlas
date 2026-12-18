"""The plugin contract uses an in-process test double, with real WSGI and SQLite sessions."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from http.cookies import SimpleCookie
from io import BytesIO
import json
import os
import sqlite3
import subprocess
import sys
from unittest.mock import patch
from urllib.parse import parse_qs, urlencode, urlsplit

from test_company import CompanyCase, APP_HEADER
from tools.admin import digest, permissions
from tools.plugins import Identity
from tools.company import App


ATLAS_PLUGIN_API = 1
RETURN = "/?project=desk#/summary"


class Provider:
    def __init__(self, settings):
        self.settings = settings

    def begin(self, state):
        return self.settings.get("url", "https://login.example.org/") + "?state=" + state, "request-1"

    def verify(self, fields, request_id):
        if fields.get("id") != request_id:
            raise ValueError("private diagnostic")
        return fields["subject"]

    def metadata(self):
        return b"<provider/>"


def register(api, settings):
    if settings.get("broken"):
        raise RuntimeError("private diagnostic")
    api.auth(Provider(settings))


class PluginTests(CompanyCase):
    def setUp(self):
        env = patch.dict(os.environ)
        env.start()
        self.addCleanup(env.stop)
        for name in ("ATLAS_PLUGINS_FILE", "ATLAS_LOCAL_DEMO", "ATLAS_HTTP_LOCAL"):
            os.environ.pop(name, None)
        super().setUp()
        self.path = self.state.home.parent / "providers.json"
        self.config = dict(id="work", module=__name__, label="Work", settings={},
                           users={"opaque-subject": "member", "missing": "nobody"})

    def configure(self, *entries, secure=True):
        self.path.write_text(json.dumps({"version": 1, "plugins": entries or [self.config]}))
        os.environ["ATLAS_PLUGINS_FILE"] = str(self.path)
        self.app = App(self.state, secure=secure)

    def endpoint(self, path, body=None, kind="application/x-www-form-urlencoded"):
        data = b"" if body is None else body
        response = []
        env = {"PATH_INFO": path, "REQUEST_METHOD": "GET" if body is None else "POST",
               "wsgi.input": BytesIO(data), "CONTENT_TYPE": kind, "CONTENT_LENGTH": str(len(data)),
               "HTTP_COOKIE": self.cookie}
        raw = b"".join(self.app(env, lambda status, h: response.append((int(status[:3]), dict(h)))))
        (status, self.headers), = response
        return status, raw

    def begin(self, name="work"):
        url = self.request("auth-start", {"provider": name, "return_to": RETURN}, headers=APP_HEADER)["url"]
        flow = SimpleCookie(self.headers["Set-Cookie"])["__Host-atlas-flow"]
        self.cookie = flow.key + "=" + flow.value
        return dict(RelayState=parse_qs(urlsplit(url).query)["state"][0], id="request-1", subject="opaque-subject")

    def callback(self, fields, *, accepted=False, name="work", **kwargs):
        data = fields if isinstance(fields, bytes) else urlencode(fields).encode()
        status, raw = self.endpoint("/auth/" + name + "/callback", data, **kwargs)
        self.assertEqual((status, raw), (303, b""))
        self.assertEqual(self.headers["Location"], RETURN if accepted else "/?auth_error=1")
        if accepted:
            cookie = SimpleCookie(self.headers["Set-Cookie"])["__Host-atlas"]
            self.cookie = cookie.key + "=" + cookie.value
            return cookie
        self.assertNotIn("Set-Cookie", self.headers)

    def test_disabled(self):
        self.assertEqual(self.request("auth-providers"), {"providers": []})
        self.assertEqual(self.login()[1]["user"], "member")
        with self.assertRaises(ValueError):
            self.configure(secure=False)
        with patch.dict(os.environ, ATLAS_HTTP_LOCAL="1"), self.assertRaises(ValueError):
            self.configure()
        with patch.dict(os.environ, ATLAS_LOCAL_DEMO="1"), self.assertRaises(ValueError):
            self.configure()

    def test_configuration(self):
        self.configure(self.config, dict(self.config, id="second"))
        self.assertEqual(list(self.app.providers), ["work", "second"])
        for invalid in (dict(self.config, id="bad/path"), dict(self.config, settings={"broken": True}),
                        dict(self.config, module="missing.provider"), dict(self.config, users={"x": "*"})):
            with self.assertRaises(ValueError) as error:
                self.configure(invalid)
            self.assertNotIn("private diagnostic", str(error.exception))
        with self.assertRaises(ValueError):
            self.configure(self.config, self.config)
        with patch.object(sys.modules[__name__], "ATLAS_PLUGIN_API", 2), self.assertRaises(ValueError):
            self.configure()
        with patch("tools.plugins.__file__", str(self.path.parent / "tools/plugins.py")), self.assertRaises(ValueError):
            self.configure()
        self.path = self.state.home / "config.json"
        with self.assertRaises(ValueError):
            self.configure()
        self.path = self.state.home.parent / "providers.json"
        self.path.write_text('{"version":1,"plugins":[],"plugins":[]}')
        with self.assertRaises(ValueError):
            App(self.state)

    def test_discovery(self):
        self.configure()
        self.assertEqual(self.request("auth-providers"), {"providers": [{"id": "work", "label": "Work"}]})
        self.assertEqual(self.endpoint("/auth/work/metadata"), (200, b"<provider/>"))
        self.assertIn("application/xml", self.headers["Content-Type"])
        self.assertEqual(self.endpoint("/auth/missing/metadata")[0], 404)
        with patch.object(Provider, "metadata", side_effect=RuntimeError):
            self.assertEqual(self.endpoint("/auth/work/metadata")[0], 502)
        class Basic:
            begin = Provider.begin
            verify = Provider.verify
        with patch.object(sys.modules[__name__], "register", lambda api, settings: api.auth(Basic())):
            self.configure()
            self.assertEqual(self.endpoint("/auth/work/metadata")[0], 404)

    def test_start(self):
        self.configure()
        body = {"provider": "work"}
        self.request("auth-start", body, status=403)
        self.request("auth-start", body, headers=APP_HEADER | {"HTTP_SEC_FETCH_SITE": "cross-site"}, status=403)
        self.request("auth-start", {"provider": "unknown"}, headers=APP_HEADER, status=404)
        for target in ("//example.org/", "/\\example.org", "https://example.org", "/?x\r\nInjected: yes"):
            self.request("auth-start", dict(body, return_to=target), headers=APP_HEADER, status=400)
        fields = self.begin()
        cookie = SimpleCookie(self.headers["Set-Cookie"])["__Host-atlas-flow"]
        self.assertTrue(cookie["secure"] and cookie["httponly"])
        self.assertEqual((cookie["samesite"], cookie["max-age"], cookie["path"]), ("None", "300", "/"))
        self.assertNotEqual(cookie.value, fields["RelayState"])
        self.configure(dict(self.config, settings={"url": "http://example.org/"}))
        self.request("auth-start", body, headers=APP_HEADER, status=502)

    def test_callback(self):
        self.configure()
        cookie = self.callback(self.begin(), accepted=True)
        self.assertTrue(cookie["secure"] and cookie["httponly"])
        self.assertEqual((cookie["samesite"], cookie["max-age"]), ("Lax", "28800"))
        session = self.request("session")
        self.assertEqual(session["user"], "member")
        self.assertFalse(session["administrator"])
        self.assertEqual({p["id"] for p in session["projects"]}, {"desk", "market"})
        self.assertEqual(self.request("workspace", project="market")["source"]["access"]["tests"], "none")
        self.request("workspace", project="internal", status=403)
        with self.state.db() as db:
            self.assertTrue(db.execute("SELECT 1 FROM audit WHERE user='member' AND action='login:work'").fetchone())
        self.request("logout", {}, headers=APP_HEADER, status=403)
        self.csrf = session["csrf"]
        self.authenticated("logout", {})
        self.request("session", status=401)

    def test_mapping(self):
        self.configure()
        for subject in ("Opaque-subject", "opaque-subject ", "member@example.org", "member", "missing"):
            self.callback(dict(self.begin(), subject=subject))
        with self.state.db() as db:
            self.assertEqual([r[0] for r in db.execute("SELECT id FROM users")], ["member"])
            self.assertEqual(db.execute("SELECT COUNT(*) FROM sessions").fetchone()[0], 0)

    def test_state(self):
        self.configure(self.config, dict(self.config, id="other"))
        fields, cookie = self.begin(), self.cookie
        self.cookie = ""
        self.callback(fields)
        self.begin()
        self.callback(fields)
        self.cookie = cookie
        self.callback(fields, name="other")
        self.app = App(self.state)
        self.callback(fields, accepted=True)
        self.cookie = cookie
        self.callback(fields)
        fields = self.begin()
        with self.state.db() as db:
            db.execute("UPDATE auth_flows SET expiry=0")
        self.callback(fields)

    def test_form(self):
        self.configure()
        fields = self.begin()
        encoded = urlencode(fields).encode()
        self.callback(fields, kind="text/plain")
        self.callback(encoded + b"&subject=opaque-subject")
        self.callback(encoded + b"&broken=%ZZ")
        self.callback(encoded + b"&pad=" + b"x" * (1024 * 1024))
        self.callback(fields, accepted=True)

    def test_failure(self):
        self.configure()
        fields = self.begin()
        self.callback(dict(fields, id="wrong"))
        self.assertNotIn("private diagnostic", str(self.headers))
        self.assertNotIn(fields["RelayState"], str(self.headers))
        self.callback(fields)

    def test_revocation(self):
        self.configure()
        self.login()
        local = self.cookie
        for entries in ([dict(self.config, users={"changed": "member"})], []):
            self.configure()
            self.callback(self.begin(), accepted=True)
            session = self.cookie
            pending, browser = self.begin(), self.cookie
            if entries:
                self.configure(*entries)
            else:
                os.environ.pop("ATLAS_PLUGINS_FILE")
                self.app = App(self.state)
            self.cookie = session
            self.request("session", status=401)
            self.configure()
            self.cookie = browser
            self.callback(pending)
            self.cookie = local
            self.assertEqual(self.request("session")["user"], "member")

    def external(self, subject="employee-123", groups=(), issuer="directory", provider="work", accepted=True):
        with patch.object(Provider, "verify", return_value=Identity(subject, issuer, groups)):
            self.callback(self.begin(provider), accepted=accepted, name=provider)
        if accepted:
            return self.request("session")

    def test_provision(self):
        del self.config["users"]
        self.configure(dict(self.config, auto_provision=True))
        first = self.external()
        name = first["user"]
        self.assertRegex(name, "^ext-[a-f0-9]{32}$")
        self.assertEqual(first["projects"], [])
        self.assertFalse(first["administrator"])
        self.request("workspace", project="desk", status=403)
        self.request("login", {"name": name, "password": "!"}, headers=APP_HEADER, status=401)
        with self.assertRaises(ValueError):
            self.state.account(name, self.credentials["password"], "changed@example.org")
        self.app = App(self.state)
        self.assertEqual(self.external()["user"], name)
        with self.state.db() as db:
            self.assertEqual([r[0] for r in db.execute("SELECT email FROM users WHERE id!='member'")],
                             [name + "@users.invalid"])
            audit = [dict(row) for row in db.execute("SELECT * FROM audit WHERE user=?", (name,))]
        self.assertEqual([a["action"] for a in audit], ["provision:work", "login:work", "login:work"])
        self.assertNotIn("employee-123", str(audit))

    def test_isolation(self):
        config = dict(self.config, auto_provision=True)
        self.configure(config, dict(config, id="second"))
        user = self.external("member")["user"]
        other = self.external("member", issuer="another")["user"]
        second = self.external("member", provider="second")["user"]
        email = self.external("member@example.org")["user"]
        self.assertEqual(len({user, other, second, email, "member"}), 5)
        self.assertEqual(self.external("opaque-subject")["user"], "member")
        self.external("missing", accepted=False)
        self.configure(dict(config, users={"link": user}))
        self.external("link", accepted=False)
        self.state.account("ext-" + "a" * 32, self.credentials["password"], "local@example.org")
        with patch("tools.plugins.digest", wraps=digest) as hashed:
            hashed.side_effect = lambda value: "a" * 64 if "occupied" in value else digest(value)
            self.external("occupied", accepted=False)
        self.assertTrue(self.state.login("ext-" + "a" * 32, self.credentials["password"]))
        with self.state.db() as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM external_identities").fetchone()[0], 4)

    def test_parallel_provision(self):
        self.configure(dict(self.config, auto_provision=True))
        def sign_in(_):
            return self.state.plugin_session(None, "work", self.app.providers["work"].stamp,
                                             identity=digest("same verified identity"))
        with ThreadPoolExecutor(max_workers=4) as pool:
            sessions = list(pool.map(sign_in, range(4)))
        self.assertNotIn(None, sessions)
        self.assertEqual(len(set(sessions)), 4)
        with self.state.db() as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM external_identities").fetchone()[0], 1)
            self.assertEqual(db.execute("SELECT COUNT(DISTINCT user) FROM sessions").fetchone()[0], 1)
            self.assertEqual(db.execute("SELECT COUNT(*) FROM audit WHERE action='provision:work'").fetchone()[0], 1)

    def test_group_access(self):
        rules = {"Builders": {"desk": "developer", "market": "guest", "future": "owner"},
                 "Reviewers": {"desk": "qa"}, "Admins": {"internal": "owner"}}
        self.configure(dict(self.config, auto_provision=True, group_grants=rules))
        first = self.external(groups=("Builders", "Reviewers", "admins", "owner"))
        self.assertFalse(first["administrator"])
        self.assertEqual([p["id"] for p in first["projects"]], ["desk", "market"])
        self.request("workspace", project="internal", status=403)
        self.assertEqual(self.request("workspace", project="desk")["source"]["access"], permissions("read,edit,edit"))
        self.assertEqual(self.request("workspace", project="market")["source"]["access"], permissions("guest"))
        self.csrf = first["csrf"]
        self.authenticated("create", {"revision": self.sha}, project="market", status=403)
        branch = self.authenticated("create", {"revision": self.sha}, project="desk")["branch"]
        target = {"project": "desk", "branch": branch}
        editor = self.request("files", **target)
        changes = {"tests.atlas": editor["files"]["tests.atlas"] + "\n# Test\n"}
        new = self.authenticated("commit", {"revision": self.sha, "message": "Test", "changes": changes}, **target)
        self.assertNotEqual(new["revision"], self.sha)
        with self.state.db() as db:
            self.assertFalse(db.execute("SELECT * FROM grants WHERE user=?", (first["user"],)).fetchall())
            rows = [dict(r) for r in db.execute("SELECT * FROM audit WHERE user=?", (first["user"],))]
        self.assertEqual({r["project"]: r["revision"] for r in rows if r["action"] == "groups:work"},
                         {"desk": "read,edit,edit", "market": "read,none,none"})
        self.assertNotIn("Builders", str(rows))
        self.state.grant(first["user"], "desk", "analyst")
        self.request("session", status=401)
        self.external(groups=("Builders", "Reviewers"))
        self.assertEqual(self.request("workspace", project="desk")["source"]["access"], permissions("owner"))

    def test_group_refresh(self):
        self.configure(dict(self.config, group_grants={"Team": {"internal": "owner", "desk": "developer"}}),
                       dict(self.config, id="second", group_grants={"Team": {"internal": "guest"}}))
        self.login()
        local = self.cookie
        self.external("opaque-subject", ("Team",), provider="second")
        other = self.cookie
        self.external("opaque-subject", ("Team",))
        old = self.cookie
        self.assertEqual(self.request("workspace", project="internal")["source"]["access"], permissions("owner"))
        self.assertEqual(self.request("workspace", project="desk")["source"]["access"], permissions("read,edit,edit"))
        session = self.external("opaque-subject")
        self.assertEqual([p["id"] for p in session["projects"]], ["desk", "market"])
        self.request("workspace", project="internal", status=403)
        self.assertEqual(self.request("workspace", project="desk")["source"]["access"], permissions("qa"))
        self.cookie = old
        self.request("session", status=401)
        self.cookie = other
        self.assertEqual(self.request("workspace", project="internal")["source"]["access"], permissions("guest"))
        self.cookie = local
        self.request("workspace", project="internal", status=403)
        self.assertEqual(self.request("workspace", project="desk")["source"]["access"], permissions("qa"))

    def test_group_config(self):
        for rules in (None, [], {"": {"desk": "qa"}}, {"Team": {}}, {" Team": {"desk": "qa"}},
                      {"Team": {"*": "qa"}}, {"Team": {"desk": "administrator"}}, {"Team": {"desk": "edit,edit,edit"}}):
            with self.assertRaises(ValueError):
                self.configure(dict(self.config, group_grants=rules))
        for value in (1, "false", None):
            with self.assertRaises(ValueError):
                self.configure(dict(self.config, auto_provision=value))
        self.configure(dict(self.config, auto_provision=True, group_grants={"Team": {"internal": "owner"}}))
        self.callback(dict(self.begin(), subject="employee-123"))
        self.callback(self.begin(), accepted=True)
        self.assertEqual(self.request("session")["user"], "member")
        self.external(issuer="", accepted=False)
        for groups in ("Team", ("Team", ""), ("Team", None), ("Team",) * 257):
            self.external(groups=groups, accepted=False)
        with self.state.db() as db:
            self.assertFalse(db.execute("SELECT * FROM external_identities").fetchall())
            self.assertFalse(db.execute("SELECT * FROM session_grants").fetchall())

    def test_group_revocation(self):
        config = dict(self.config, auto_provision=True, group_grants={"Team": {"desk": "viewer"}})
        self.configure(config)
        name = self.external(groups=("Team",))["user"]
        backup = self.path.with_name("backup.sqlite")
        subprocess.run([sys.executable, "-B", "-m", "tools.admin", "backup", str(backup)],
                       env=dict(os.environ, ATLAS_HOME=str(self.state.home)), check=True)
        with closing(sqlite3.connect(backup)) as db:
            self.assertFalse(db.execute("SELECT * FROM sessions").fetchall())
            self.assertFalse(db.execute("SELECT * FROM session_grants").fetchall())
            self.assertEqual(db.execute("SELECT user FROM external_identities").fetchone()[0], name)
        self.assertEqual(self.request("session")["projects"][0]["id"], "desk")
        self.configure(dict(config, group_grants={}))
        self.request("session", status=401)
        with self.state.db() as db:
            self.assertFalse(db.execute("SELECT * FROM session_grants").fetchall())
        session = self.external(groups=("Team",))
        self.assertEqual((session["user"], session["projects"]), (name, []))
