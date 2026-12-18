"""Operator commands, local Git and authenticated WSGI on isolated Atlas databases."""

import ast
from contextlib import closing, redirect_stderr, redirect_stdout
from io import StringIO
import json
import os
import secrets
import sqlite3
import subprocess
import sys
from unittest.mock import patch

from test_company import APP_HEADER, CompanyCase, ROOT
from tools import admin
from tools.repo import Repo


class AdministrationTests(CompanyCase):
    def command(self, *args, password=None, error=False):
        """Run the actual parser and command, replacing only interactive password input."""
        out, err = StringIO(), StringIO()
        mask = os.umask(0o077)
        try:
            with (
                patch.dict(os.environ, ATLAS_HOME=str(self.state.home)),
                patch.object(sys, "argv", ["tools.admin", *args]),
                patch.object(admin.getpass, "getpass", side_effect=[password, password]),
                redirect_stdout(out), redirect_stderr(err),
            ):
                if error:
                    with self.assertRaises(SystemExit) as failure:
                        admin.main()
                    self.assertEqual(failure.exception.code, 2)
                    self.assertEqual(out.getvalue(), "")
                    return err.getvalue()
                admin.main()
                return out.getvalue().strip()
        finally:
            os.umask(mask)

    def test_accounts(self):
        args = ("user", "author", "--email")
        previous = secrets.token_hex(6)
        for password, email in (
            (previous[:-1], "author@example.org"),
            (secrets.token_hex(129), "author@example.org"),
            (previous, "not-an-address"),
        ):
            with self.subTest(length=len(password), email=email):
                self.command(*args, email, password=password, error=True)
                with self.state.db() as db:
                    self.assertIsNone(db.execute("SELECT id FROM users WHERE id='author'").fetchone())
        self.command(*args, "author@example.org", password=previous)
        self.credentials = {"name": "author", "password": previous}
        self.assertEqual(self.login()[1]["user"], "author")
        current = secrets.token_hex(128)
        self.command(*args, "new@example.org", password=current)
        with self.state.db() as db:
            rows = db.execute("SELECT email FROM users WHERE id='author'").fetchall()
            self.assertEqual([r["email"] for r in rows], ["new@example.org"])
        self.request("session", status=401)
        self.request("login", self.credentials, headers=APP_HEADER, status=401)
        self.credentials["password"] = current
        self.assertEqual(self.login()[1]["user"], "author")

    def test_permissions(self):
        self.login()

        def reenter(*args):
            self.command(*args)
            self.request("session", status=401)
            return self.login()[1]

        self.assertTrue(reenter("administrator", "member")["administrator"])
        self.assertIn("repositories", self.request("catalog"))
        args = ("grant", "member", "desk")
        self.command(*args, "none,edit,read", error=True)
        self.assertEqual(self.request("workspace", project="desk")["source"]["access"],
                         {"analysis": "read", "code": "read", "tests": "edit"})
        reenter(*args, "read,edit,none")
        edited = self.request("workspace", project="desk")
        rights = {"analysis": "read", "code": "edit", "tests": "none"}
        self.assertEqual(edited["source"]["access"], rights)
        self.assertTrue(edited["model"]["implements"])
        self.assertFalse(edited["model"]["tests"])
        self.assertFalse(reenter("administrator", "member", "--revoke")["administrator"])
        self.request("catalog", status=403)
        self.assertEqual(self.request("workspace", project="desk")["source"]["access"], rights)
        session = reenter(*args, "revoke")
        self.assertEqual([p["id"] for p in session["projects"]], ["market"])
        self.request("workspace", project="desk", status=403)
        self.assertEqual(self.request("workspace", project="market")["source"]["access"],
                         {"analysis": "read", "code": "none", "tests": "none"})

    def test_catalog(self):
        self.login()
        self.request("catalog", status=403)
        self.state.admin("member")
        self.login()
        token = self.command("ci-token", "desk")
        with self.state.db() as db:
            encoded = db.execute("SELECT password FROM users WHERE id='member'").fetchone()[0]
        catalog = self.request("catalog")
        ids = {"desk", "market", "internal"}
        self.assertEqual({row["id"] for row in catalog["projects"]}, ids)
        self.assertEqual({row["id"] for row in catalog["repositories"]}, ids)
        for repo in catalog["repositories"]:
            self.assertEqual((repo["base"], repo["enabled"]), ("main", 1))
        self.request("workspace", project="internal", status=403)
        output = self.command("list")
        rows = [ast.literal_eval(line) for line in output.splitlines()]
        self.assertEqual({r["id"] for r in rows if "provider" in r}, ids)
        self.assertEqual({r["id"] for r in rows if "title" in r}, ids)
        self.assertIn({"user": "member"}, rows)
        self.assertIn({"id": "member", "email": "member@example.org"}, rows)
        grants = {r["project"]: json.loads(r["rights"]) for r in rows if r.get("user") == "member" and "rights" in r}
        self.assertEqual(grants, {"desk": admin.permissions("qa"), "market": admin.permissions("guest")})
        for value in (token, admin.digest(token), self.credentials["password"], encoded):
            self.assertFalse(value in output or value in json.dumps(catalog))

    def test_repositories(self):
        self.state.admin("member")
        self.login()
        source = {"id": "support", "remote": "https://denied.invalid/desk.git",
                  "web": "https://denied.invalid/desk"}
        with patch.dict(os.environ, ATLAS_GIT_HOSTS="allowed.invalid"), patch.object(Repo, "refresh") as fetch:
            self.authenticated("repository", source, status=403)
            fetch.assert_not_called()
        self.command("repository", "support", str(self.state.home.parent / "origin.git"))

        def repository():
            return next(r for r in self.request("catalog")["repositories"] if r["id"] == "support")

        saved = repository()
        self.assertEqual((saved["base"], saved["enabled"]), ("main", 1))
        layers = self.request("paths", project="desk")["layers"]
        for part in layers.values():
            part["repository"] = "support"
        project = {"id": "help", "title": "Help", "layers": layers}
        self.authenticated("save-project", project)
        before = self.request("workspace", project="help")
        site = "https://gitlab.example.org/team/support"
        update = {"id": "support", "edit": True, "provider": "gitlab", "enabled": False, "web": site}
        self.authenticated("repository", update | {"web": site + "?query=1"}, status=422)
        self.assertEqual(repository(), saved)
        self.authenticated("repository", update)
        self.assertEqual(repository(), saved | {"web": site, "provider": "gitlab", "enabled": 0})
        self.authenticated("save-project", project | {"id": "other"}, status=422)
        self.assertNotIn("other", {p["id"] for p in self.request("catalog")["projects"]})
        after = self.request("workspace", project="help")
        self.assertEqual(before["source"]["revision"], after["source"]["revision"])
        self.assertEqual(after["model"], before["model"])

    def test_register_project(self):
        work = self.state.home.parent / "work"

        def git(*args):
            subprocess.run(
                ["git", "-c", "core.hooksPath=/dev/null", "-c", "user.name=Tester",
                 "-c", "user.email=qa@example.org", *args], cwd=work, check=True,
                env={"PATH": os.environ["PATH"], "HOME": str(work.parent)}, capture_output=True,
            )

        git("checkout", "-b", "broken")
        (work / "support/atlas.project.json").write_text("{", encoding="utf-8")
        git("commit", "-am", "Invalid manifest")
        args = ("project", "retry", str(work / ".git"), "--root", "support", "--base")
        for branch in ("absent", "broken"):
            with self.subTest(branch=branch):
                error = self.command(*args, branch, error=True)
                self.assertIn("основной ветки" if branch == "absent" else "atlas.project.json", error)
                with self.state.db() as db:
                    for table in ("projects", "repositories"):
                        self.assertIsNone(db.execute(f"SELECT id FROM {table} WHERE id='retry'").fetchone())
                self.assertFalse((self.state.home / "cache/retry").exists())
        self.assertTrue(self.command(*args, "main").endswith(self.sha))
        self.state.grant("member", "retry", "viewer")
        self.login()
        result = self.request("workspace", project="retry")
        self.assertEqual(result["source"]["revision"], self.sha)
        self.assertEqual(result["model"]["product"]["id"], "Helpdesk")

    def test_layer_credentials(self):
        self.state.admin("member")
        self.login()
        source = ROOT / "examples/helpdesk/atlas"
        manifest = json.loads((source / "atlas.project.json").read_text())
        layers = {k: {"source": "api", "repository": "shared", "paths": paths}
                  for k, paths in manifest["layers"].items()}
        for project in ("east", "west"):
            self.authenticated("save-project", {"id": project, "title": project, "layers": layers})

        def config(project):
            return next(p for p in self.request("catalog")["projects"] if p["id"] == project)

        def key(action, project="east", layer="analysis"):
            return self.authenticated("layer-key", {
                "action": action, "layer": layer, "project": project, "version": config(project)["version"]
            })

        def send(token, status, project="east", layer="analysis", sequence=1):
            return self.request("publish", {
                "repository": "shared", "branch": "main", "commit": f"{sequence:040x}",
                "sequence": sequence,
                "files": {p: (source / p).read_text() for p in manifest["layers"][layer]},
            }, project=project, layer=layer, status=status,
                headers={"HTTP_AUTHORIZATION": "Bearer " + token})

        old = key("issue")["token"]
        self.assertTrue(old)
        self.assertEqual(config("east")["publications"]["analysis"], {"hasKey": True})
        self.assertFalse(old in json.dumps(self.request("catalog")))
        key("issue", layer="code")
        key("issue", project="west")
        send(old, 401, layer="code")
        send(old, 401, project="west")
        current = key("rotate")["token"]
        self.assertFalse(old == current)
        send(old, 401)
        result = send(current, 200)
        self.assertEqual((result["layer"], result["commit"]), ("analysis", f"{1:040x}"))
        self.assertEqual(key("revoke"), {"revoked": True})
        send(current, 401, sequence=2)
        retained = config("east")["publications"]["analysis"]
        self.assertFalse(retained["hasKey"])
        self.assertEqual((retained["sequence"], retained["sha"]), (1, result["commit"]))

    def test_run_credentials(self):
        self.login()
        model = self.request("workspace", project="desk")["model"]
        name, test = next(iter(model["tests"].items()))
        scenario = model["scenarios"][test["scenario"]]
        payload = {
            "revision": self.sha, "created": "2026-03-20T12:00:00Z", "environment": "CI",
            "results": [{
                "test": name, "status": "passed", "checks": test["covers"],
                "steps": [s["id"] for s in scenario["steps"]],
            }],
        }

        def submit(key, status, project="desk", environment="CI"):
            self.request("run", payload | {"environment": environment}, project=project,
                         headers={"HTTP_AUTHORIZATION": "Bearer " + key}, status=status)

        old = self.command("ci-token", "desk")
        self.command("ci-token", "market")
        submit(old, 401, project="market")
        current = self.command("ci-token", "desk")
        self.assertTrue(old and current and old != current)
        submit(old, 401)
        submit(current, 200)
        saved = self.request("workspace", project="desk", revision=self.sha)["source"]
        self.assertEqual(saved["report"], payload)
        self.assertEqual(self.command("ci-token", "desk", "--revoke"), "")
        submit(current, 401, environment="replacement")
        retained = self.request("workspace", project="desk", revision=self.sha)["source"]
        self.assertEqual(retained["report"], payload)
        self.assertEqual(retained["run"], saved["run"])

    def test_audit(self):
        timestamp = 1774008000
        with patch("tools.admin.time.time", return_value=timestamp):
            for n in range(101):
                self.state.audit("member", f"event-{n}", "desk", "main", self.sha)
        records = [ast.literal_eval(line) for line in self.command("audit").splitlines()]
        self.assertEqual(len(records), 100)
        self.assertEqual([r["action"] for r in records], [f"event-{n}" for n in range(100, 0, -1)])
        newest = records[0]
        self.assertEqual(
            (newest["user"], newest["project"], newest["branch"], newest["revision"], newest["created"]),
            ("member", "desk", "main", self.sha, timestamp),
        )
        with self.state.db() as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM audit WHERE action='event-0'").fetchone()[0], 1)

    def test_backup(self):
        self.login()
        path = self.state.home.parent / "backup.sqlite"
        self.command("backup", str(path))
        with self.state.db() as live, closing(sqlite3.connect(path)) as copy:
            for query in ("SELECT id,title FROM projects ORDER BY id",
                          "SELECT user,project,rights FROM grants ORDER BY user,project"):
                expected = [tuple(row) for row in live.execute(query)]
                self.assertTrue(expected)
                self.assertEqual(copy.execute(query).fetchall(), expected)
            self.assertEqual(copy.execute("SELECT COUNT(*) FROM sessions").fetchone()[0], 0)
        self.assertEqual(self.request("session")["user"], "member")
        first = path.read_bytes()
        self.state.audit("member", "after-backup", "desk")
        self.command("backup", str(path), error=True)
        self.assertTrue(path.read_bytes() == first)

    def test_health(self):
        def probe(method, expected):
            response = []
            body = b"".join(self.app(
                {"REQUEST_METHOD": method, "PATH_INFO": "/healthz"},
                lambda code, fields: response.append((int(code.split()[0]), dict(fields))),
            ))
            ((status, headers),) = response
            self.assertEqual(status, expected)
            if method == "HEAD":
                self.assertEqual(body, b"")
            else:
                self.assertEqual(int(headers["Content-Length"]), len(body))
            return headers["Content-Length"], body

        with patch.object(Repo, "refresh") as fetch:
            length, body = probe("GET", 200)
            self.assertEqual(json.loads(body), {"ok": True})
            self.assertEqual(probe("HEAD", 200)[0], length)
            with patch.object(self.state, "file", self.state.home / "empty.sqlite"), self.assertLogs("atlas"):
                _, failure = probe("GET", 500)
                self.assertEqual(set(json.loads(failure)), {"error"})
                self.assertNotIn(b"projects", failure)
                self.assertNotIn(str(self.state.file).encode(), failure)
                probe("HEAD", 500)
            self.assertEqual(probe("GET", 200), (length, body))
            fetch.assert_not_called()
