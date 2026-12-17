"""Pipeline authentication, versioning, failure isolation and mixed-layer permissions."""

import json
from itertools import product
import os
import subprocess
import sys
from unittest.mock import patch

from test_company import APP_HEADER, CompanyCase, ROOT
from tools.admin import Store, digest
from tools.company import App
from tools.publish import collect, publish


class PipelineTests(CompanyCase):
    def setUp(self):
        super().setUp()
        self.state.admin("member")
        self.login()
        self.source = ROOT / "examples/helpdesk/atlas"
        self.layers = {
            k: {"repository": "shared", "paths": paths, "source": "api", "base": "main"}
            for k, paths in json.loads((self.source / "atlas.project.json").read_text())["layers"].items()
        }
        self.layers["tests"]["web"] = "https://gitlab.example/team/qa"
        self.layers["tests"]["provider"] = "gitlab"
        self.project = "flows"
        self.keys = {}

    def config(self):
        return next(p for p in self.request("catalog")["projects"] if p["id"] == self.project)

    def save(self, edit=False):
        data = {"title": "Проект", "layers": self.layers, "id": self.project}
        if edit:
            data.update(edit=True, version=self.config()["version"])
        return self.authenticated("save-project", data)

    def key(self, k, action="issue"):
        data = {"project": self.project, "layer": k, "action": action, "version": self.config()["version"]}
        result = self.authenticated("layer-key", data)
        if "token" in result:
            self.keys[k] = result["token"]
        return result

    def send(self, k, seq=1, status=200, token=None, **change):
        files = {
            p: (self.source / p).read_text() for p in self.layers[k]["paths"] if (self.source / p).is_file()
        }
        body = {
            "commit": f"{seq:040x}",
            "branch": "main",
            "repository": "shared",
            "sequence": seq,
            "files": files,
        }
        return self.request(
            "publish",
            body | change,
            status=status,
            project=self.project,
            layer=k,
            headers={"HTTP_AUTHORIZATION": "Bearer " + (token or self.keys[k])},
        )

    def test_each_of_the_eight_source_combinations(self):
        original = self.layers
        for index, choices in enumerate(product(("git", "api"), repeat=3)):
            with self.subTest(sources=choices):
                self.project = "combo" + str(index)
                self.layers = {}
                for (k, part), kind in zip(original.items(), choices):
                    self.layers[k] = (
                        part
                        if kind == "api"
                        else {
                            "source": "git",
                            "repository": "desk",
                            "paths": ["support/" + p for p in part["paths"]],
                        }
                    )
                selected = [k for k, v in self.layers.items() if v["source"] == "api"]
                self.assertEqual(self.save()["pending"], selected)
                for k in selected:
                    self.key(k)
                    self.send(k)
                obj = self.request("workspace", project=self.project)
                self.assertEqual(len(obj["model"]["tests"]), 6)
                for k, part in self.layers.items():
                    info = obj["source"]["layers"][k]
                    self.assertEqual(info["source"], part["source"])
                    self.assertEqual(info["branch"], "main")
                    self.assertEqual(info["sha"], self.sha if part["source"] == "git" else f"{1:040x}")
                    self.assertEqual(obj["source"]["access"][k], "read" if k in selected else "edit")

    def test_no_git_including_initial_setup_and_restart(self):
        # Remove every Git connection from this instance.
        self.state = Store(self.state.home.parent / "empty")
        self.state.account("member", self.credentials["password"], "m@example.org")
        self.state.admin("member")
        self.app = App(self.state)
        self.login()
        with patch("subprocess.Popen", side_effect=AssertionError("Git must not run")):
            self.assertEqual(self.request("catalog")["repositories"], [])
            result = self.save()
            self.assertEqual(result["pending"], ["analysis", "code", "tests"])
            for k in self.layers:
                self.key(k)
            self.assertTrue(self.request("workspace", project=self.project)["pending"])
            self.assertEqual(self.send("tests")["status"], "waiting")
            self.assertEqual(self.send("code")["status"], "waiting")
            self.assertEqual(self.request("workspace", project=self.project)["missing"], ["analysis"])
            rev = self.send("analysis")["revision"]
            self.app = App(Store(self.state.home))
            initial = self.request("workspace", project=self.project)
            info = initial["source"]
            self.assertEqual(rev, info["revision"])
            self.assertEqual(set(info["access"].values()), {"read"})
            self.assertEqual(len(initial["model"]["tests"]), 6)
            self.assertEqual(
                info["references"]["timeout"]["url"],
                f"https://gitlab.example/team/qa/-/blob/{1:040x}/tests/test_flow.py#L42-49",
            )
            self.authenticated(
                "create", {"revision": rev, "layout": info["layout"]}, project=self.project, status=403
            )
            self.request("file", project=self.project, ref="tests:timeout", status=403)
            self.assertEqual(self.send("tests")["status"], "unchanged")
            revised = self.send("tests", seq=3)["revision"]
            self.assertNotEqual(revised, rev)
            self.send("tests", seq=2, status=409)
            self.send("tests", status=409)
            self.assertEqual(self.request("head", project=self.project)["revision"], revised)
            self.assertEqual(len(self.request("history", project=self.project)["commits"]), 2)
            past = self.request("workspace", project=self.project, revision=rev)
            self.assertEqual(past["source"]["references"], info["references"])
            self.assertEqual(self.request("catalog")["repositories"], [])

    def test_key_scope_rotation_and_no_secret_disclosure(self):
        self.save()
        old = self.key("code")["token"]
        self.assertNotIn(old, json.dumps(self.request("catalog")))
        self.assertNotIn("channel", json.dumps(self.request("paths", project=self.project)))
        with self.state.db() as db:
            self.assertEqual(db.execute("SELECT token FROM layer_keys").fetchone()[0], digest(old))
        self.send("tests", token=old, status=401)
        self.send("code", token=self.ci_token(), status=401)
        self.request(
            "run", {}, project=self.project, headers={"HTTP_AUTHORIZATION": "Bearer " + old}, status=401
        )
        self.request(
            "publish",
            {},
            project="desk",
            layer="code",
            headers={"HTTP_AUTHORIZATION": "Bearer " + old},
            status=401,
        )
        self.request("layer-key", {}, headers=APP_HEADER, status=403)
        self.key("code", "rotate")
        self.send("code", token=old, status=401)
        self.send("code")
        self.key("code", "revoke")
        self.send("code", status=401)
        self.state.admin("member", False)
        self.login()
        self.authenticated("layer-key", {}, status=403)

    def test_strict_files_and_atomic_rejection(self):
        self.save()
        for k in self.layers:
            self.key(k)
        wrong = {"tests.atlas": (self.source / "implementation.atlas").read_text()}
        self.send("tests", files=wrong, status=422)
        self.send("tests", files={"tests.atlas": "bad dsl"}, status=422)
        for k in self.layers:
            self.send(k)
        before = self.request("workspace", project=self.project)
        for body in [
            {"commit": "bad"},
            {"branch": "other"},
            {"repository": "bad"},
            {"sequence": True},
            {"files": {}},
            {"files": {"../tests.atlas": "bad"}},
            {"files": {"tests.atlas": None}},
            {"files": {"tests.atlas": "bad", "debug.py": "print(0)"}},
        ]:
            self.send("tests", seq=2, status=422, **body)
        self.send("tests", files={"tests.atlas": 'atlas "0.1"'}, status=409)
        self.send(
            "tests",
            seq=2,
            files={
                "tests.atlas": (self.source / "tests.atlas").read_text().replace("sla_boundary", "absent")
            },
            status=422,
        )
        self.send("code", seq=2, files={"implementation.atlas": "x" * 1048577}, status=413)
        self.assertEqual(self.request("workspace", project=self.project), before)
        self.assertEqual(self.config()["publications"]["tests"]["sequence"], 1)

    def test_switching_one_layer_preserves_the_others(self):
        self.save()
        for k in self.layers:
            self.key(k)
            self.send(k)
        self.layers["code"] = {
            "source": "git",
            "repository": "desk",
            "paths": ["support/implementation.atlas"],
        }
        self.assertEqual(self.save(edit=True)["pending"], [])
        self.send("code", status=401)
        self.send("tests", seq=2)
        info = self.request("workspace", project=self.project)["source"]
        self.assertEqual(info["access"], {"analysis": "read", "code": "edit", "tests": "read"})
        self.assertEqual(info["layers"]["tests"]["source"], "api")
        start = {"revision": info["revision"], "layout": info["layout"]}
        branch = self.authenticated("create", start, project=self.project)["branch"]
        target = {"branch": branch, "project": self.project}
        files = self.request("files", **target)["files"]
        file = "desk/support/implementation.atlas"
        self.assertEqual(list(files), [file])
        self.authenticated(
            "commit",
            start | {"message": "X", "changes": {"api.tests/tests.atlas": "bad"}},
            status=403,
            **target,
        )
        self.authenticated(
            "commit", start | {"message": "X", "changes": {file: files[file] + "\n"}}, **target
        )
        self.layers["tests"]["base"] = "release"
        self.assertEqual(self.save(edit=True)["pending"], ["tests"])
        self.send("tests", seq=3, status=401)
        self.key("tests")
        self.send("tests", branch="release")
        self.assertEqual(
            self.request("workspace", project=self.project)["source"]["access"]["tests"], "read"
        )
        self.state.grant("member", self.project, "guest")
        self.login()
        info = self.request("workspace", project=self.project)["source"]
        self.assertEqual(set(info["layers"]), {"analysis"})
        self.assertEqual(info["references"], {})

    def test_client_rejects_tags_unsafe_addresses_and_paths(self):
        for path in ("example.py", "../outside.atlas", "x/.hidden.atlas"):
            with self.assertRaises(ValueError):
                collect([path])
        for url in ("http://atlas.example/api/publish", "https://user:pass@atlas.example/api/publish"):
            with self.assertRaises(ValueError):
                publish(url, {}, "no-credentials")
        for tag in ({"CI_COMMIT_TAG": "main"}, {"GITHUB_REF_TYPE": "tag"}):
            result = subprocess.run(
                [
                    sys.executable,
                    str(ROOT / "tools/publish.py"),
                    "--url",
                    "https://atlas.example/api/publish",
                    "--repository",
                    "shared",
                    "tests.atlas",
                ],
                capture_output=True,
                text=True,
                env={**tag, "PATH": os.environ["PATH"], "PYTHONUTF8": "1"},
            )
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("тега", result.stderr)

    def test_config_and_key_validation(self):
        self.layers["tests"]["source"] = "unknown"
        base = {"id": self.project, "title": "Test", "layers": self.layers}
        self.authenticated("check-project", base, status=422)
        self.layers["tests"]["source"] = "api"
        self.layers["code"]["paths"] = ["../outside.atlas"]
        self.authenticated("save-project", base, status=422)
        self.layers["code"]["paths"] = ["implementation.atlas"]
        self.layers["analysis"]["paths"].append("domain.atlas")
        self.authenticated("save-project", base, status=422)
        self.layers["analysis"]["paths"].pop()
        self.save()
        self.key("analysis")
        body = {
            "project": self.project,
            "layer": "analysis",
            "version": self.config()["version"],
            "action": "issue",
        }
        self.authenticated("layer-key", body, status=409)
        self.authenticated("layer-key", body | {"action": "rotate", "version": "stale"}, status=409)
        self.send("analysis")
        self.state.admin("member", False)
        self.login()
        self.request("publisher", status=403)
        self.request("layer-status", project=self.project, status=403)
