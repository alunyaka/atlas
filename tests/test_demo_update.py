"""Offline upgrade exercises against disposable local Git, SQLite and the WSGI API."""

from contextlib import redirect_stderr, redirect_stdout
import fcntl
import io
import json
import os
from pathlib import Path
import secrets
import shutil
import subprocess
import sys
import unittest
from tempfile import TemporaryDirectory
from unittest.mock import patch
from urllib.parse import parse_qsl

from test_company import CompanyCase, ROOT
from tools import company, local_demo, seed
from tools.admin import Store


INSTALLED = "refs/atlas-demo/installed"
BASELINE = "atlas/demo/baseline"
SAMPLES = local_demo.SAMPLES


class DemoUpdateTests(CompanyCase):
    @classmethod
    def setUpClass(cls):
        # Two old installations at the same absolute paths as the copies restored by install().
        temp = TemporaryDirectory(prefix="Atlas upgrade ")
        cls.addClassCleanup(temp.cleanup)
        cls.home = Path(temp.name) / "data"
        cls.password = secrets.token_urlsafe(24)
        case = cls()
        case.state = Store(cls.home)
        case.state.account("demo", cls.password, "demo@example.org")
        case.state.admin("demo")
        # Alter only public files as they are copied into the old release. This lets seed
        # generate the real tag ancestry, reports and signed-in API publications for it.
        old = {
            ROOT / "tools/check_build.py",
            ROOT / "examples/helpdesk/atlas/domain.atlas",
            ROOT / "examples/marketplace/implementation.atlas",
            ROOT / "examples/marketplace/tests.atlas",
            ROOT / "examples/storefront/shopping.atlas",
        }
        copy = shutil.copyfile

        def old_release(src, dest, **kwargs):
            result = copy(src, dest, **kwargs)
            if Path(src) in old:
                with Path(dest).open("ab") as output:
                    output.write(b"\n# previous release\n")
            return result

        with patch("tools.seed.shutil.copyfile", side_effect=old_release), redirect_stdout(io.StringIO()):
            for name in ("helpdesk", "marketplace", "storefront", "atlas"):
                title, role = SAMPLES[name]
                seed.sample(case.state, name, title)
                # Volumes created before --update have no installation marker.
                case.git(name, "update-ref", "-d", INSTALLED)
                case.state.grant("demo", name, role)
                if name == "marketplace":
                    case.connect()
                    local_demo.mixed_project(case, case.origin(name))
                    case.authenticated("logout", {})
                    shutil.copytree(cls.home, cls.home.parent / "three")
        cls.home.rename(cls.home.parent / "five")

    def setUp(self):
        self.addCleanup(shutil.rmtree, self.home, ignore_errors=True)
        self.addCleanup(os.umask, os.umask(0o077))
        environment = patch.dict(os.environ, ATLAS_LOCAL_DEMO="1", ATLAS_HTTP_LOCAL="1", ATLAS_HOME=str(self.home))
        environment.start()
        self.addCleanup(environment.stop)

    def install(self, snapshot="five"):
        shutil.copytree(self.home.parent / snapshot, self.home, dirs_exist_ok=True)
        self.state = Store(self.home)

    def connect(self):
        self.app = company.App(self.state)
        self.cookie = self.csrf = ""
        self.credentials = {"name": "demo", "password": self.password}
        self.login()

    def call(self, path, body=None, *, token=None):
        """Adapter for local_demo.mixed_project. Dispatch the real routes without sockets."""
        route, _, params = path.partition("?")
        action = route.removeprefix("/api/")
        query = dict(parse_qsl(params))
        if token:
            return self.request(action, body, headers={"HTTP_AUTHORIZATION": "Bearer " + token}, **query)
        if body is not None:
            return self.authenticated(action, body, **query)
        return self.request(action, **query)

    def origin(self, name):
        return self.home / "samples" / (name + ".git")

    def git(self, name, *args):
        return subprocess.check_output(
            ["git", "-c", "core.hooksPath=/dev/null", "-C", self.origin(name), *args],
            text=True, timeout=20, stderr=subprocess.PIPE,
        ).strip()

    def head(self, name):
        return self.git(name, "rev-parse", "refs/heads/main")

    def rows(self, *tables):
        with self.state.db() as db:
            return {key: [tuple(row) for row in db.execute(f"SELECT * FROM {key} ORDER BY rowid")] for key in tables}

    def invoke(self, *flags, password=None, status=0, prompt=True):
        password = self.password if password is None else password
        output = io.StringIO()
        with redirect_stdout(output), redirect_stderr(output), patch("getpass.getpass", return_value=password) as ask:
            with patch.object(sys, "argv", ["local_demo", "--update", *flags]):
                try:
                    result = local_demo.main()
                    code = 0 if result is None else result
                except SystemExit as error:
                    code = error.code if isinstance(error.code, int) else 1
                    if isinstance(error.code, str):
                        print(error)
        text = output.getvalue()
        self.assertNotIn(password, text)
        self.assertEqual(code, status, text)
        self.assertEqual(ask.call_count, int(prompt))
        return text

    def test_access(self):
        self.invoke(status=1, prompt=False)
        self.assertFalse((self.home / "atlas.sqlite").exists())
        self.install()
        initial = {name: self.head(name) for name in SAMPLES}
        self.invoke(password="invalid-password", status=1)
        pending = self.home / ".demo-pending"
        pending.touch()
        self.invoke(status=1)
        self.assertTrue(pending.exists())
        pending.unlink()
        self.state.admin("demo", False)
        self.invoke(status=1)
        self.assertEqual({name: self.head(name) for name in SAMPLES}, initial)
        self.assertEqual(self.rows("administrators")["administrators"], [])
        self.assertFalse(self.rows("sessions")["sessions"])

    def test_mode(self):
        self.install()
        before = self.head("atlas")
        for key in ("ATLAS_LOCAL_DEMO", "ATLAS_HTTP_LOCAL"):
            with self.subTest(key=key), patch.dict(os.environ, {key: "0"}):
                self.assertIn("compose.demo.yaml", self.invoke(status=1, prompt=False))
        for flag in ("--check", "--add-atlas", "--add-storefront"):
            with self.subTest(flag=flag):
                self.assertIn("--update", self.invoke(flag, status=2, prompt=False))
        self.assertEqual(self.head("atlas"), before)

    def test_locks(self):
        self.install()
        before = self.head("atlas")
        with (self.home / ".demo-lock").open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            self.invoke(status=1, prompt=False)
        app = company.create_app()
        try:
            self.invoke(status=1, prompt=False)
        finally:
            app._demo_lock.close()
        self.assertEqual(self.head("atlas"), before)

    def test_legacy(self):
        self.install("three")
        self.assertEqual({p[0] for p in self.rows("projects")["projects"]}, {"market-ci", "marketplace", "helpdesk"})
        output = self.invoke()
        self.connect()
        self.assertEqual({p["id"] for p in self.request("session")["projects"]}, set(SAMPLES) | {"market-ci"})
        for name in ("atlas", "storefront"):
            self.assertIn(name + " · добавлен", output)
            self.assertTrue(self.origin(name).is_dir())
            workspace = self.request("workspace", project=name)
            self.assertEqual(workspace["source"]["revision"], self.head(name))
            self.assertTrue(workspace["model"]["tests"])
            self.assertEqual(set(workspace["model"]["tests"]), set(workspace["source"]["references"]))
            if name == "storefront":
                self.assertIn("tests:add_to_korzina", workspace["source"]["sources"])
        atlas = self.request("workspace", project="atlas")
        self.assertIn("code:BuildFiles.inspect", atlas["source"]["sources"])
        self.assertIn("tests/test_company.py#L", atlas["source"]["references"]["qa_commit"]["url"])

    def test_upgrade(self):
        self.install()
        custom = self.home / "customer.git"
        shutil.copytree(self.origin("helpdesk"), custom)
        self.state.register("customer", str(custom), "atlas", "main", title="Client project")
        self.state.account("reviewer", secrets.token_urlsafe(16), "reviewer@example.org")
        self.state.grant("reviewer", "customer", "owner")
        self.state.grant("demo", "storefront", "viewer")
        self.connect()
        old = {name: self.head(name) for name in SAMPLES}
        branch = self.authenticated("create", {"revision": old["helpdesk"]}, project="helpdesk")["branch"]
        target = {"project": "helpdesk", "branch": branch}
        files = self.request("files", **target)["files"]
        change = {"domain.atlas": files["domain.atlas"] + "\n# Customer draft\n"}
        draft = {"revision": old["helpdesk"], "changes": change, "base": {"domain.atlas": files["domain.atlas"]}}
        self.authenticated("draft", draft, **target)
        tables = ("projects", "users", "administrators", "grants", "repositories", "layouts", "drafts")
        settings = self.rows(*tables)
        output = self.invoke()
        self.assertEqual(self.rows(*tables), settings)
        self.assertEqual(subprocess.check_output(["git", "-C", custom, "rev-parse", "main"], text=True).strip(),
                         old["helpdesk"])
        self.connect()
        self.assertEqual(self.request("files", **target)["draft"], draft)
        self.assertEqual(self.git("helpdesk", "rev-parse", branch), old["helpdesk"])
        for name in SAMPLES:
            self.assertIn(name + " · обновлён", output)
            self.assertNotEqual(self.head(name), old[name])
            self.git(name, "merge-base", "--is-ancestor", old[name], "main")
            previous = self.request("workspace", project=name, revision=old[name])
            self.assertEqual(previous["source"]["revision"], old[name])
        refs = {name: self.git(name, "show-ref") for name in SAMPLES}
        history = self.rows("publications", "runs", "evidence")
        repeat = self.invoke()
        for name in SAMPLES:
            self.assertIn(name + " · без изменений", repeat)
            self.assertEqual(self.git(name, "show-ref"), refs[name])
        self.assertEqual(self.rows(*history), history)
        self.assertEqual(self.rows(*tables), settings)

    def test_lessons(self):
        self.install()
        names = ("demo-v1.0", "demo-v2.0", "demo-audit-before", "demo-audit-after")
        old = {tag: self.git("atlas", "rev-parse", tag) for tag in names}
        self.invoke()
        current = {tag: self.git("atlas", "rev-parse", tag) for tag in names}
        for tag in names:
            self.assertNotEqual(current[tag], old[tag])
            self.git("atlas", "merge-base", "--is-ancestor", old[tag], "main")
        self.assertEqual(self.git("atlas", "rev-parse", BASELINE), current["demo-v1.0"])
        self.connect()
        main = self.request("workspace", project="atlas")["source"]
        self.assertIn("inventory", main["evidence"])
        self.assertIsNone(main["report"])
        for revisions in (old, current):
            for tag, tests in (("demo-audit-before", {"qa_commit"}),
                               ("demo-audit-after", {"qa_commit", "qa_commit_audit"})):
                report = self.request("workspace", project="atlas", revision=revisions[tag])["source"]["report"]
                self.assertEqual(report["revision"], revisions[tag])
                self.assertEqual({result["test"] for result in report["results"]}, tests)
        self.assertEqual(self.git("atlas", "rev-parse", INSTALLED), main["revision"])
        self.assertIn("atlas · без изменений", self.invoke())
        self.assertEqual(self.git("atlas", "rev-parse", INSTALLED), main["revision"])
        self.assertEqual({tag: self.git("atlas", "rev-parse", tag) for tag in names}, current)

    def market_keys(self):
        self.connect()
        version = self.request("workspace", project="market-ci")["source"]["layout"]
        return {
            layer: self.authenticated("layer-key", {
                "project": "market-ci", "layer": layer, "action": "issue", "version": version,
            })["token"]
            for layer in ("code", "tests")
        }

    def test_market(self):
        self.install()
        keys = self.market_keys()
        old = self.head("marketplace")
        before = self.rows("publications", "layer_keys")
        self.assertEqual(len(before["publications"]), 2)
        output = self.invoke()
        for name in ("marketplace", "market-ci"):
            self.assertIn(name + " · обновлён", output)
        new = self.head("marketplace")
        self.assertNotEqual(new, old)
        after = self.rows("publications", "layer_keys")
        self.assertEqual(after["layer_keys"], before["layer_keys"])
        self.assertEqual(len(after["publications"]), 4)
        for row in before["publications"]:
            self.assertIn(row, after["publications"])
            self.assertEqual(row[1], old)
            self.assertIn((row[0], new, row[2] + 1), [p[:3] for p in after["publications"]])
        self.connect()
        mixed = self.request("workspace", project="market-ci")["source"]
        self.assertEqual({k: v["sha"] for k, v in mixed["layers"].items()}, dict.fromkeys(("analysis", *keys), new))
        for layer, token in keys.items():
            self.assertNotIn(token, output)
            file = "implementation.atlas" if layer == "code" else "tests.atlas"
            payload = dict(repository="marketplace", branch="main", commit=new, sequence=2,
                           files={file: (ROOT / "examples/marketplace" / file).read_text(encoding="utf-8")})
            replay = self.call("/api/publish?project=market-ci&layer=" + layer, payload, token=token)
            self.assertEqual(replay["status"], "unchanged")

    def test_custom_market(self):
        self.install()
        token = self.market_keys()["tests"]
        file = "tests.atlas"
        payload = dict(repository="marketplace", branch="main", commit="a" * 40, sequence=7,
                       files={file: self.git("marketplace", "show", "main:" + file) + "\n# customer\n"})
        result = self.call("/api/publish?project=market-ci&layer=tests", payload, token=token)
        self.assertEqual(result["status"], "published")
        before = self.rows("publications", "layer_keys", "snapshots")
        head = self.head("marketplace")
        output = self.invoke(status=1)
        self.assertNotIn(token, output)
        for name in ("marketplace", "market-ci"):
            self.assertIn(name + " · пропущен ·", output)
        self.assertEqual(self.head("marketplace"), head)
        self.assertEqual(self.rows(*before), before)
        self.connect()
        layers = self.request("workspace", project="market-ci")["source"]["layers"]
        self.assertEqual(layers["tests"]["sha"], payload["commit"])
        self.assertEqual(layers["code"]["sha"], head)

    def test_conflicts(self):
        self.install()
        custom = self.git("helpdesk", "-c", "user.name=Member", "-c", "user.email=member@example.org",
                          "commit-tree", "main^{tree}", "-p", "main", "-m", "User commit")
        self.git("helpdesk", "update-ref", "refs/heads/main", custom)
        self.git("storefront", "branch", "atlas/member/store", "main")
        old_tag = self.git("atlas", "rev-parse", "demo-v2.0")
        self.git("atlas", "update-ref", "refs/tags/demo-v2.0", self.head("atlas"))
        # The incoming release would change the file layout under an existing working branch.
        copy = shutil.copyfile

        def new_layout(src, dest, **kwargs):
            result = copy(src, dest, **kwargs)
            if Path(src) == ROOT / "examples/storefront/atlas.project.json":
                manifest = json.loads(Path(dest).read_text())
                manifest["layers"]["analysis"].reverse()
                Path(dest).write_text(json.dumps(manifest))
            return result

        protected = {name: self.git(name, "show-ref") for name in ("helpdesk", "atlas", "storefront")}
        with patch("tools.seed.shutil.copyfile", side_effect=new_layout):
            output = self.invoke(status=1)
        for name, refs in protected.items():
            self.assertIn(name + " · пропущен ·", output)
            self.assertEqual(self.git(name, "show-ref"), refs)
        self.assertIn("манифест", output)
        self.git("atlas", "update-ref", "refs/tags/demo-v2.0", old_tag)
        self.connect()
        target = {"project": "atlas", "branch": BASELINE}
        form = self.request("files", **target)
        path = next(iter(form["files"]))
        text = form["files"][path]
        draft = {"revision": form["revision"], "base": {path: text}, "changes": {path: text + "\n# note\n"}}
        self.authenticated("draft", draft, **target)
        refs = self.git("atlas", "show-ref")
        self.assertIn("черновик", self.invoke(status=1))
        self.assertEqual(self.git("atlas", "show-ref"), refs)
        self.assertEqual(self.request("files", **target)["draft"], draft)

    def test_ownership(self):
        self.install("three")
        self.state.register("another", str(self.origin("helpdesk")), "atlas", "main")
        market = self.origin("marketplace")
        target = market.rename(self.home / "external.git")
        market.symlink_to(target, target_is_directory=True)
        occupied = self.origin("storefront")
        occupied.mkdir()
        (occupied / "note").write_text("Customer files")
        heads = {name: self.head(name) for name in ("marketplace", "helpdesk")}
        original = self.rows("publications", "layouts")
        output = self.invoke(status=1)
        self.assertIn("atlas · добавлен", output)
        self.assertEqual(self.git("atlas", "rev-parse", INSTALLED), self.head("atlas"))
        for name in ("marketplace", "market-ci", "storefront", "helpdesk"):
            self.assertRegex(output, name + r" · пропущен · \S")
        self.assertTrue(market.is_symlink())
        self.assertEqual({name: self.head(name) for name in heads}, heads)
        self.assertEqual(self.rows(*original), original)
        self.assertEqual((occupied / "note").read_text(), "Customer files")
        self.assertNotIn("storefront", {row[0] for row in self.rows("projects")["projects"]})

    def test_recovery(self):
        from tools import demo_update

        class PowerLoss(BaseException):
            pass

        self.install()
        before = self.rows("publications", "snapshots")
        previous = self.git("marketplace", "show-ref")
        install = demo_update._install_data

        def interrupt(db, staged, name, *args):
            install(db, staged, name, *args)
            if name == "marketplace":
                raise PowerLoss

        with patch.object(demo_update, "_install_data", side_effect=interrupt), self.assertRaises(PowerLoss):
            self.invoke()
        self.assertNotEqual(self.git("marketplace", "show-ref"), previous)
        self.assertEqual(self.rows(*before), before)
        with redirect_stdout(io.StringIO()):
            app = company.create_app()
        try:
            self.assertEqual(self.git("marketplace", "show-ref"), previous)
            self.assertEqual(self.rows(*before), before)
            self.assertEqual(self.rows("demo_update")["demo_update"], [])
        finally:
            app._demo_lock.close()
        self.assertIn("market-ci · обновлён", self.invoke())
        self.assertNotEqual(self.git("marketplace", "show-ref"), previous)
        self.assertEqual(self.rows("demo_update")["demo_update"], [])
        self.connect()
        layers = self.request("workspace", project="market-ci")["source"]["layers"]
        self.assertEqual({v["sha"] for v in layers.values()}, {self.head("marketplace")})


# Script tests
class UpdateScriptTests(unittest.TestCase):
    def test_update_script(self):
        """Exercise the host command without access to the machine's Docker daemon."""
        with TemporaryDirectory(prefix="demo script ") as folder:
            root = Path(folder)
            shutil.copyfile(ROOT / "update-demo.sh", root / "update-demo.sh")
            log = root / "calls"
            docker = root / "docker"
            docker.write_text("""#!/bin/sh
echo "$*" >> calls
case "$*" in
    "volume inspect "*demo-test_demo-data) echo "demo-test:demo-data";;
    *"build atlas") test "$FAIL" != build;;
    *"tools.local_demo --update") test "$FAIL" != update;;
esac
""", encoding="utf-8")
            docker.chmod(0o700)

            def run(failure=""):
                log.write_text("")
                result = subprocess.run(
                    ["sh", "update-demo.sh", "-p", "demo-test"], cwd=root,
                    env={"PATH": str(root) + os.pathsep + os.environ["PATH"], "TMPDIR": folder, "FAIL": failure},
                    text=True, capture_output=True, timeout=20,
                )
                self.assertEqual(result.returncode == 0, not failure, result.stderr)
                return log.read_text().splitlines()

            def actions(lines):
                return [action for line in lines for action in ("build atlas", "stop atlas", "--update", "up -d")
                        if " " + action + " " in " " + line + " "]

            expected = ["build atlas", "stop atlas", "--update", "up -d"]
            public = run()
            self.assertEqual(actions(public), expected)
            self.assertIn("compose -p demo-test -f compose.demo.yaml build atlas", public)
            self.assertEqual(actions(run("build")), ["build atlas"])
            self.assertEqual(actions(run("update")), expected)
            shutil.copytree(ROOT / "deploy/internal.example", root / ".atlas-build")
            internal = run()
            self.assertEqual(actions(internal), expected)
            for line in internal:
                if line.startswith("compose "):
                    self.assertIn("-p demo-test --env-file .atlas-build/build.env", line)
                    self.assertIn("-f compose.demo.yaml -f compose.internal.yaml", line)
            (root / ".atlas-build/build.env").unlink()
            self.assertFalse(actions(run("config")))
