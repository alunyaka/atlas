"""Проверки WSGI без сетевых соединений, с реальными SQLite, Git и паролями."""

import json
import os
import secrets
import shutil
import subprocess
import sys
import time
import unittest
from http.cookies import SimpleCookie
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import urlencode
from wsgiref.util import setup_testing_defaults

from tools.admin import Store, digest
from tools.company import App, LIMIT


ROOT = Path(__file__).resolve().parents[1]
APP_HEADER = {"HTTP_X_ATLAS": "1"}


class CompanyCase(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        home = Path(tmp.name)
        origin = home / "origin.git"
        work = home / "work"
        work.mkdir()
        shutil.copytree(ROOT / "examples/helpdesk/atlas", work / "support")
        shutil.copytree(
            ROOT / "examples/marketplace",
            work / "market",
            ignore=shutil.ignore_patterns(".git", "__pycache__", ".pytest_cache"),
        )

        def git(*args):
            return subprocess.check_output(
                [
                    "git",
                    "-c",
                    "core.hooksPath=/dev/null",
                    "-c",
                    "user.name=Tester",
                    "-c",
                    "user.email=qa@example.org",
                    *args,
                ],
                cwd=work,
                text=True,
                env={"PATH": os.environ["PATH"], "HOME": str(home)},
                stderr=subprocess.PIPE,
            ).strip()

        git("init", "--initial-branch=main", "-q")
        git("add", ".")
        git("commit", "-qm", "Start")
        git("clone", "--bare", "-q", ".", str(origin))
        self.sha = git("rev-parse", "HEAD")
        self.state = Store(home / "data")
        self.state.register("desk", str(origin), "support", "main", title="Desk")
        self.state.register("market", str(origin), "market", "main", title="Market")
        self.state.register("internal", str(origin), "support", "main", title="Private project")
        self.credentials = {"name": "member", "password": secrets.token_urlsafe(20)}
        self.state.account("member", self.credentials["password"], "member@example.org")
        self.state.grant("member", "desk", "qa")
        self.state.grant("member", "market", "guest")
        self.app = App(self.state)
        self.cookie = ""
        self.csrf = ""

    def request(self, action, body=None, *, status=200, headers=None, **query):
        raw = body if isinstance(body, bytes) else json.dumps(body).encode()
        env = {
            "REQUEST_METHOD": "GET" if body is None else "POST",
            "PATH_INFO": "/api/" + action,
            "QUERY_STRING": urlencode(query),
            "HTTP_COOKIE": self.cookie,
            "wsgi.url_scheme": "https",
        }
        if body is not None:
            env.update(
                {
                    "CONTENT_TYPE": "application/json",
                    "CONTENT_LENGTH": str(len(raw)),
                    "wsgi.input": BytesIO(raw),
                }
            )
        env.update(headers or {})
        setup_testing_defaults(env)
        responses = []
        output = b"".join(self.app(env, lambda code, fields: responses.append((code, dict(fields)))))
        ((code, self.headers),) = responses
        self.assertEqual(int(code.split()[0]), status, output.decode()[:500])
        self.assertEqual(self.headers["Content-Length"], str(len(output)))
        self.assertIn("no-store", self.headers["Cache-Control"])
        self.assertEqual(self.headers["X-Content-Type-Options"], "nosniff")
        self.assertIn("frame-ancestors 'none'", self.headers["Content-Security-Policy"])
        self.assertNotIn("Access-Control-Allow-Origin", self.headers)
        data = json.loads(output)
        if status >= 400:
            self.assertEqual(set(data), {"error"})
        return data

    def login(self):
        self.request("login", self.credentials, headers=APP_HEADER)
        jar = SimpleCookie(self.headers["Set-Cookie"])
        cookie = jar[self.app.cookie]
        self.cookie = cookie.key + "=" + cookie.value
        session = self.request("session")
        self.csrf = session["csrf"]
        return cookie, session

    def authenticated(self, action, body, **kwargs):
        headers = APP_HEADER | {"HTTP_X_ATLAS_CSRF": self.csrf}
        return self.request(action, body, headers=headers, **kwargs)

    def ci_token(self, *args):
        return subprocess.check_output(
            [sys.executable, "-m", "tools.admin", "ci-token", "desk", *args],
            cwd=ROOT,
            text=True,
            env=dict(os.environ, ATLAS_HOME=str(self.state.home)),
        ).strip()


class CompanyTests(CompanyCase):
    def test_catalog_authorization_and_restricted_remotes(self):
        self.login()
        self.request("catalog", status=403)
        self.request("paths", project="desk", status=403)
        for action in ("repository", "check-project", "save-project"):
            self.authenticated(action, {}, status=403)
        self.state.admin("member")
        _, session = self.login()
        self.assertTrue(session["administrator"])
        self.assertEqual(len(self.request("catalog")["repositories"]), 3)
        self.request("save-project", {}, headers=APP_HEADER, status=403)
        self.authenticated("repository", {"id": "local", "remote": str(self.state.home)}, status=403)
        self.authenticated(
            "repository", {"id": "desk", "edit": True, "web": "javascript:alert(1)"}, status=422
        )
        layout = self.request("paths", project="desk")["layers"]
        self.assertEqual(layout["tests"]["paths"], ["support/tests.atlas"])
        body = {"id": "project", "title": "One", "layers": layout}
        for path in ("../file.atlas", "/file.atlas", "foo.py", ".hidden.atlas"):
            layout["tests"]["paths"] = [path]
            self.authenticated("check-project", body, status=422)
        layout["tests"]["paths"] = ["support/tests.atlas"]
        self.authenticated("repository", {"id": "desk", "edit": True, "enabled": False})
        self.authenticated("save-project", body, status=422)

    def test_transition_from_a_manifest_keeps_grants_and_protects_drafts(self):
        self.state.admin("member")
        self.login()
        layers = self.request("paths", project="desk")["layers"]
        self.assertEqual(layers["tests"]["paths"], ["support/tests.atlas"])
        config = {"id": "desk", "title": "Migrated", "edit": True, "version": None, "layers": layers}
        project = {"project": "desk"}
        start = {"revision": self.sha}
        branch = self.authenticated("create", start, **project)["branch"]
        paths = self.request("files", branch=branch, **project)["files"]
        file = "tests.atlas"
        self.authenticated(
            "draft",
            start | {"changes": {file: paths[file] + "\n"}, "base": paths},
            branch=branch,
            **project
        )
        self.authenticated("save-project", config, status=409)
        self.authenticated("draft", start | {"changes": {}}, branch=branch, **project)
        self.authenticated("save-project", config)
        snapshot = self.request("workspace", branch=branch, **project)["source"]
        self.assertEqual(snapshot["access"], {"analysis": "read", "tests": "edit", "code": "read"})
        self.assertTrue(snapshot["layout"])
        self.assertEqual(
            list(self.request("files", branch=branch, **project)["files"]), ["support/tests.atlas"]
        )
        self.authenticated("commit", start | {"changes": {}}, branch=branch, status=409, **project)
        self.authenticated("save-project", config, status=409)
        self.authenticated("save-project", config | {"version": snapshot["layout"], "title": "Renamed"})
        self.assertEqual(self.request("workspace", **project)["source"]["layout"], snapshot["layout"])

    def test_three_repositories_and_commit_isolation(self):
        from tools.catalog import save_repo

        self.state.admin("member")
        self.login()
        root = self.state.home.parent
        source = ROOT / "examples/helpdesk/atlas"
        manifest = json.loads((source / "atlas.project.json").read_text())
        config = {"id": "split", "title": "Pilot", "layers": {}}
        heads = {}
        origins = {}
        for layer, names in manifest["layers"].items():
            rid = "team-" + layer
            work = root / rid
            folder = work / "atlas"
            folder.mkdir(parents=True)
            for name in names:
                shutil.copyfile(source / name, folder / name)
            if layer == "tests":
                shutil.copytree(
                    source.parent / "tests", work / "tests", ignore=shutil.ignore_patterns("__pycache__")
                )
            (work / "unused.atlas").write_text("deliberately invalid")

            def git(*args):
                return subprocess.check_output(
                    [
                        "git",
                        "-c",
                        "core.hooksPath=/dev/null",
                        "-c",
                        "user.name=t",
                        "-c",
                        "user.email=t@example.org",
                        *args,
                    ],
                    cwd=work,
                    text=True,
                ).strip()

            base = "develop" if layer == "tests" else "main"
            git("init", "-q", "--initial-branch=" + base)
            git("add", ".")
            git("commit", "-qm", "Initial")
            heads[layer] = git("rev-parse", "HEAD")
            origins[layer] = str(work) + ".git"
            git("clone", "--bare", "-q", ".", origins[layer])
            save_repo(
                self.state,
                {
                    "id": rid,
                    "remote": origins[layer],
                    "web": "https://github.com/acme/" + rid,
                    "base": base,
                },
                local=True,
            )
            config["layers"][layer] = {"repository": rid, "paths": ["atlas/" + p for p in names]}
        self.assertEqual(self.authenticated("check-project", config)["tests"], 6)
        self.authenticated("save-project", config)
        main = {"project": "split"}
        initial = self.request("workspace", **main)["source"]
        test_link = initial["references"]["timeout"]["url"]
        self.assertEqual(
            test_link,
            "https://github.com/acme/team-tests/blob/" + heads["tests"] + "/tests/test_flow.py#L42-L49",
        )
        self.assertTrue(initial["multiple"])
        edit = config | {"edit": True, "version": "stale"}
        self.authenticated("save-project", edit, status=409)
        self.authenticated("save-project", edit | {"version": initial["layout"], "title": "Updated"})
        start = {"revision": initial["revision"], "layout": initial["layout"]}
        self.authenticated("create", start | {"layout": "stale"}, status=409, **main)
        branch = self.authenticated("create", start, **main)["branch"]
        query = main | {"branch": branch}
        files = self.request("files", **query)["files"]
        test = "team-tests/atlas/tests.atlas"
        code = "team-code/atlas/implementation.atlas"
        changes = {test: files[test].replace("42:49", "42:48")}
        payload = start | {"message": "Range", "changes": changes}
        self.authenticated(
            "commit", payload | {"changes": changes | {code: files[code] + "\n"}}, status=422, **query
        )
        self.authenticated(
            "commit", payload | {"changes": {"team-tests/tests/test_flow.py": "edit"}}, status=403, **query
        )
        new = self.authenticated("commit", payload, **query)["revision"]
        active = self.request("workspace", **query)["source"]
        sha = active["layers"]["tests"]["sha"]
        self.assertEqual(active["revision"], new)
        self.assertNotEqual(sha, heads["tests"])
        self.assertEqual(
            active["references"]["timeout"]["url"],
            test_link.replace(heads["tests"], sha).replace("L49", "L48"),
        )
        self.assertEqual(active["layers"]["code"]["sha"], heads["code"])
        self.assertEqual(
            git("--git-dir=" + origins["tests"], "diff", "--name-only", heads["tests"], sha),
            "atlas/tests.atlas",
        )
        self.assertEqual(git("--git-dir=" + origins["code"], "branch", "--list", branch), "")
        self.assertEqual(self.request("workspace", **main)["source"]["revision"], initial["revision"])
        old = self.request("workspace", revision=start["revision"], **query)
        self.assertEqual(old["source"]["references"]["timeout"]["url"], test_link)
        self.assertEqual(len(self.request("history", **query)["commits"]), 2)
        self.authenticated("commit", payload, status=409, **query)
        self.state.grant("member", "split", "guest")
        self.login()
        guest = self.request("workspace", **query)["source"]
        self.assertNotIn("tests", guest["layers"])
        self.assertEqual(guest["references"], {})

    def test_login_logout_and_cookie_policy(self):
        self.request("session", status=401)
        self.request("workspace", project="desk", status=401)
        self.request("login", self.credentials | {"password": "wrong"}, headers=APP_HEADER, status=401)
        self.assertNotIn("Set-Cookie", self.headers)
        cookie, session = self.login()
        self.assertEqual(cookie.key, "__Host-atlas")
        self.assertTrue(cookie["secure"])
        self.assertTrue(cookie["httponly"])
        self.assertEqual(cookie["samesite"], "Lax")
        self.assertEqual(cookie["path"], "/")
        self.assertEqual(cookie["domain"], "")
        self.assertEqual(int(cookie["max-age"]), 8 * 60 * 60)
        self.assertEqual(session["user"], "member")
        self.assertTrue(session["csrf"])
        with self.state.db() as db:
            stored = db.execute("SELECT id FROM sessions").fetchone()[0]
            self.assertEqual(stored, digest(cookie.value))
            self.assertNotEqual(stored, cookie.value)
            self.assertNotEqual(
                db.execute("SELECT password FROM users").fetchone()[0], self.credentials["password"]
            )
        self.authenticated("logout", {})
        cleared = SimpleCookie(self.headers["Set-Cookie"])[cookie.key]
        self.assertEqual(cleared["max-age"], "0")
        self.assertEqual(cleared.value, "")
        self.request("session", status=401)  # Повторный запрос со старой cookie.
        self.app = App(self.state, secure=False)
        local, _ = self.login()
        self.assertEqual(local.key, "atlas_local")
        self.assertFalse(local["secure"])
        self.assertTrue(local["httponly"])

    def test_project_list_filters_and_revocation(self):
        _, session = self.login()
        self.assertEqual(
            session["projects"],
            [
                {"id": "desk", "title": "Desk", "base": "main"},
                {"id": "market", "title": "Market", "base": "main"},
            ],
        )
        self.request("workspace", project="internal", status=403)
        self.request("workspace", project="missing", status=403)
        desk = self.request("workspace", project="desk")
        self.assertTrue(desk["model"]["tests"])
        market = self.request("workspace", project="market")
        self.assertNotEqual(desk["model"]["product"]["id"], market["model"]["product"]["id"])
        self.assertEqual(market["model"]["tests"], {})
        self.assertEqual(market["model"]["implements"], {})
        self.authenticated("create", {"revision": self.sha}, project="market", status=403)
        self.state.grant("member", "desk", "revoke")
        self.request("session", status=401)
        self.request("workspace", project="desk", status=401)
        _, session = self.login()
        self.assertEqual([p["id"] for p in session["projects"]], ["market"])
        self.request("workspace", project="desk", status=403)

    def test_csrf_required_for_mutations(self):
        self.request("login", self.credentials, status=403)
        self.request(
            "login",
            self.credentials,
            status=403,
            headers=APP_HEADER | {"HTTP_SEC_FETCH_SITE": "cross-site"},
        )
        self.login()
        token_header = {"HTTP_X_ATLAS_CSRF": self.csrf}
        for headers in [
            APP_HEADER,
            token_header,
            APP_HEADER | {"HTTP_X_ATLAS_CSRF": "old"},
            APP_HEADER | token_header | {"HTTP_SEC_FETCH_SITE": "same-site"},
        ]:
            with self.subTest(headers=list(headers)):
                self.request("create", {"revision": self.sha}, headers=headers, project="desk", status=403)
        self.request("logout", {}, headers=APP_HEADER, status=403)
        self.assertEqual(self.request("workspace", project="desk")["source"]["branches"], ["main"])
        self.authenticated("create", {"revision": self.sha}, project="desk")

    def test_qa_can_only_commit_tests_in_a_working_branch(self):
        self.login()
        self.request("files", project="desk", status=403)
        branch = self.authenticated("create", {"revision": self.sha}, project="desk")["branch"]
        target = {"project": "desk", "branch": branch}
        editor = self.request("files", **target)
        self.assertEqual(editor["layers"], {"tests.atlas": "tests"})
        message = {"revision": self.sha, "message": "QA update"}
        invalid = message | {"changes": {"domain.atlas": "forbidden"}}
        self.authenticated("commit", invalid, status=403, **target)
        patch = message | {"changes": {"tests.atlas": editor["files"]["tests.atlas"] + "\n# QA\n"}}
        revision = self.authenticated("commit", patch, **target)["revision"]
        self.assertNotEqual(revision, self.sha)
        self.authenticated("commit", patch, status=409, **target)
        self.assertEqual(self.request("head", **target)["revision"], revision)
        self.assertEqual(self.request("head", project="desk")["revision"], self.sha)

    def test_ci_token_limited_to_report_upload_for_one_project(self):
        token = self.ci_token()
        auth = {"HTTP_AUTHORIZATION": "Bearer " + token}
        self.request("session", headers=auth, status=401)
        self.request("workspace", project="desk", headers=auth, status=401)
        self.login()
        model = self.request("workspace", project="desk")["model"]
        name, test = next(iter(model["tests"].items()))
        scenario = model["scenarios"][test["scenario"]]
        row = {
            "test": name,
            "status": "passed",
            "checks": test["covers"],
            "steps": [s["id"] for s in scenario["steps"]],
        }
        payload = {
            "revision": self.sha,
            "created": "2026-01-02T03:04:05Z",
            "environment": "CI",
            "results": [row],
        }
        self.authenticated("run", payload, project="desk", status=401)
        saved, self.cookie = self.cookie, ""
        self.request("run", payload, project="market", headers=auth, status=401)
        self.request("run", payload | {"results": []}, project="desk", headers=auth, status=422)
        self.request("run", payload, project="desk", headers=auth)
        self.cookie = saved
        info = self.request("workspace", project="desk")["source"]
        self.assertEqual(info["report"], payload)
        self.assertTrue(info["run"])
        rotated = self.ci_token()
        self.assertNotEqual(rotated, token)
        self.request("run", payload, headers=auth, project="desk", status=401)
        self.ci_token("--revoke")
        self.request(
            "run", payload, project="desk", status=401, headers={"HTTP_AUTHORIZATION": "Bearer " + rotated}
        )

    def test_expiry_password_change_and_attempt_limit(self):
        self.login()
        with self.state.db() as db:
            db.execute("UPDATE sessions SET expiry=0")
        self.request("session", status=401)
        self.login()
        self.state.account("member", secrets.token_urlsafe(20), "member@example.org")
        self.request("session", status=401)
        self.request("login", self.credentials, headers=APP_HEADER, status=401)
        with self.state.db() as db:
            db.execute(
                "UPDATE attempts SET count=10, started=? WHERE account='member'", (int(time.time()),)
            )
        self.request("login", self.credentials, headers=APP_HEADER, status=429)

    def test_payload_and_method_contract(self):
        self.request("login", status=405)
        self.request("session", {}, status=405)
        self.request("unknown", status=404)
        for invalid in [b"{}", b"[]", b"{", b'{"a": NaN}', b'{"a":"\\ud800"}']:
            with self.subTest(invalid=invalid):
                self.request("login", invalid, headers=APP_HEADER, status=400)
        self.request(
            "login", self.credentials, headers=APP_HEADER | {"CONTENT_TYPE": "text/plain"}, status=415
        )
        self.request(
            "login", self.credentials, status=413, headers=APP_HEADER | {"CONTENT_LENGTH": str(LIMIT + 1)}
        )

    def test_qa_commit_writes_audit_once(self):
        self.login()
        self.request("files", project="desk", status=403)
        branch = self.authenticated("create", {"revision": self.sha}, project="desk")["branch"]
        target = {"project": "desk", "branch": branch}
        editor = self.request("files", **target)
        message = {"revision": self.sha, "message": "QA audit"}

        def commits():
            with self.state.db() as db:
                return [tuple(row) for row in db.execute(
                    "SELECT user,project,branch,revision FROM audit WHERE action='commit' ORDER BY id"
                )]

        forbidden = message | {"changes": {"domain.atlas": "forbidden"}}
        self.authenticated("commit", forbidden, status=403, **target)
        self.assertEqual(commits(), [])
        patch = message | {"changes": {"tests.atlas": editor["files"]["tests.atlas"] + "\n# QA audit\n"}}
        revision = self.authenticated("commit", patch, **target)["revision"]
        self.assertNotEqual(revision, self.sha)
        self.assertEqual(self.request("head", **target)["revision"], revision)
        expected = [(self.credentials["name"], "desk", branch, revision)]
        self.assertEqual(commits(), expected)
        self.authenticated("commit", patch, status=409, **target)
        self.assertEqual(commits(), expected)


if __name__ == "__main__":
    unittest.main()
