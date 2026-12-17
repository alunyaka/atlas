"""Cross-branch and immutable-snapshot comparisons via the authenticated WSGI routes."""

import json
import subprocess

from test_company import CompanyCase, ROOT


class ComparisonTests(CompanyCase):
    def setUp(self):
        super().setUp()
        self.work = self.state.home.parent / "work"
        self.origin = str(self.work.parent / "origin.git")
        self.dsl = self.work / "support"
        self.tests = self.dsl / "tests.atlas"
        self.implementation = self.dsl / "implementation.atlas"

    def git(self, *args):
        return subprocess.check_output(
            [
                "git",
                "-c",
                "core.hooksPath=/dev/null",
                "-c",
                "user.name=Agent",
                "-c",
                "user.email=agent@example.org",
                *args,
            ],
            cwd=self.work,
            text=True,
            stderr=subprocess.PIPE,
        ).strip()

    def push(self, branch):
        self.git("add", ".")
        self.git("commit", "-qm", "test change")
        self.git("push", "-q", self.origin, "HEAD:refs/heads/" + branch)
        return self.git("rev-parse", "HEAD")

    def test_sibling_branches_fixed_shas_and_reachable_tags(self):
        self.git("tag", "v1")
        self.tests.write_text(self.tests.read_text().replace("42:49", "42:48"))
        left = self.push("atlas/qa")
        self.git("tag", "-a", "candidate", "-m", "Annotation")
        self.git("checkout", "-q", "--detach", self.sha)
        self.implementation.write_text(
            self.implementation.read_text().replace("status done", "status doing", 1)
        )
        right = self.push("atlas/dev")
        self.tests.write_text(self.tests.read_text().replace("42:49", "42:47"))
        private = self.push("private")
        self.git("tag", "invisible")
        self.git("push", "-q", self.origin, "--tags")
        self.request("compare", project="desk", status=401)
        self.login()
        self.request("compare", project="internal", status=403)
        args = {"project": "desk", "leftBranch": "atlas/qa", "rightBranch": "atlas/dev"}
        data = self.request("compare", **args)
        self.assertEqual(data["left"]["source"]["revision"], left)
        self.assertEqual(data["right"]["source"]["revision"], right)
        self.assertFalse(data["left"]["source"]["writable"])
        self.assertNotIn("edit", data["right"]["source"]["access"].values())
        self.assertEqual({row["kind"] for row in data["changes"]}, {"implements", "tests"})
        history = self.request("history", project="desk", branch="atlas/qa")
        self.assertEqual({t["name"]: t["sha"] for t in history["tags"]}, {"v1": self.sha, "candidate": left})
        old = self.request("compare", **args, rightRevision=self.sha, branch="main", revision=private)
        self.assertEqual(old["right"]["source"]["revision"], self.sha)
        self.assertEqual([row["id"] for row in old["changes"]], ["timeout"])
        self.assertEqual(self.request("diff", project="desk", branch="atlas/qa")["to"], left)
        for key in ("left", "right"):
            for extra, code in (
                ({"Branch": "private"}, 404),
                ({"Revision": private}, 404),
                ({"Revision": "main~1"}, 422),
                ({"Revision": "f" * 40}, 404),
            ):
                values = {key + k: v for k, v in extra.items()}
                self.request("compare", status=code, **(args | values))
        self.request("compare", **args, rightRevision=left, status=404)
        self.state.grant("member", "desk", "guest")
        self.login()
        guest = self.request("compare", **args)
        self.assertEqual(guest["changes"], [])
        self.assertEqual(guest["left"]["source"]["availability"]["code"], "hidden")
        self.assertNotIn("test_timeout", json.dumps(guest))
        self.assertEqual(self.request("history", project="desk", branch="atlas/qa")["tags"], [])

    def test_optional_layers_do_not_look_like_deletions_or_leak_reassigned_files(self):
        self.tests.unlink()
        partial = self.push("atlas/partial")
        self.implementation.write_text("invalid DSL")
        self.push("atlas/bad")
        manifest = self.dsl / "atlas.project.json"
        current = json.loads(manifest.read_text())
        current["layers"]["tests"] = ["other.atlas"]
        manifest.write_text(json.dumps(current))
        (self.dsl / "other.atlas").write_text(
            'atlas "0.1"\ntest private for sla_boundary { '
            'target "secret.py::internal - 1:5" covers before }'
        )
        self.push("atlas/relocated")
        self.login()
        for branch in ("atlas/partial", "atlas/bad", "atlas/relocated"):
            data = self.request("compare", project="desk", rightBranch=branch)
            source = data["right"]["source"]
            self.assertEqual(source["availability"]["tests"], "missing")
            self.assertEqual(
                source["availability"]["code"], "available" if source["revision"] == partial else "invalid"
            )
            self.assertEqual(source["access"]["tests"], "none")
            self.assertTrue(data["right"]["model"]["scenarios"])
            self.assertFalse(data["right"]["model"]["tests"])
            self.assertFalse(source["references"])
            self.assertIsNone(source["report"])
            self.assertFalse(data["changes"])
            self.assertNotIn("secret.py", json.dumps(data))

    def test_artifacts_require_a_visible_binding_allowed_directory_and_regular_file(self):
        domain = self.dsl / "domain.atlas"
        domain.write_text(domain.read_text() + '\ncomponent App "Web" { kind system }\n')
        directory = self.work / "frontend"
        directory.mkdir()
        (directory / "app.ts").write_text("v1")
        (directory / "private.ts").write_text("not bound")
        (directory / "link.ts").symlink_to("private.ts")
        (directory / "other.atlas").write_text("private model")
        self.implementation.write_text(
            self.implementation.read_text()
            + """
artifact App {
    file "frontend/app.ts"
    file "frontend/link.ts"
    file "frontend/other.atlas"
    file "frontend/not-found.ts"
    file "frontend-private/file.ts"
}
"""
        )
        first = self.push("main")
        (directory / "app.ts").write_text("v2")
        self.tests.unlink()
        second = self.push("atlas/change")
        self.state.register("shop", self.origin, "support", "main", code="frontend")
        self.state.grant("member", "shop", "developer")
        self.login()
        ref = "artifact:App:0"
        expected = {ref: "frontend/app.ts"}
        self.assertEqual(self.request("workspace", project="shop")["source"]["sources"], expected)
        target = {"project": "shop", "branch": "atlas/change"}
        data = self.request("compare", project="shop", rightBranch=target["branch"])
        self.assertEqual(data["right"]["source"]["sources"], expected)
        self.assertEqual(
            data["changes"],
            [
                {
                    "kind": "sourceFiles",
                    "op": "changed",
                    "id": "frontend/app.ts",
                    "before": {"refs": [ref]},
                    "after": {"refs": [ref]},
                }
            ],
        )
        for sha, content in ((first, "v1"), (second, "v2")):
            self.assertEqual(self.request("file", **target, revision=sha, ref=ref)["text"], content)
        for illegal in (
            "frontend/private.ts",
            "artifact:App:1",
            "artifact:App:2",
            "artifact:App:3",
            "artifact:App:4",
            "artifact:App:../private.ts",
        ):
            self.request("file", **target, ref=illegal, status=403)
        self.state.grant("member", "shop", "guest")
        self.login()
        guest = self.request("compare", project="shop", rightBranch=target["branch"])
        self.assertFalse(guest["changes"])
        self.assertNotIn("frontend/app.ts", json.dumps(guest))
        self.request("file", **target, ref=ref, status=403)

    def test_bad_optional_layer_in_main_and_untrusted_analysis(self):
        self.tests.write_text("invalid tests on main")
        self.push("main")
        manifest = self.dsl / "atlas.project.json"
        data = json.loads(manifest.read_text())
        data["layers"]["analysis"] = ["../sensitive.atlas"]
        manifest.write_text(json.dumps(data))
        self.push("atlas/unsafe")
        self.login()
        data = self.request("compare", project="desk", rightRevision=self.sha)
        self.assertEqual(data["left"]["source"]["availability"]["tests"], "invalid")
        self.assertTrue(data["right"]["model"]["tests"])
        self.assertEqual(data["changes"], [])
        error = self.request("compare", project="desk", rightBranch="atlas/unsafe", status=422)
        self.assertNotIn("sensitive.atlas", error["error"])
        self.assertIn("Правая", error["error"])

    def test_api_only_and_mixed_revisions_are_bound_to_saved_snapshots(self):
        self.state.admin("member")
        self.login()
        root = ROOT / "examples/helpdesk/atlas"
        manifest = json.loads((root / "atlas.project.json").read_text())
        for project in ("api", "mixed"):
            layers = {
                k: {"source": "api", "repository": "pipeline", "paths": v}
                for k, v in manifest["layers"].items()
            }
            layers["tests"]["web"] = "https://github.com/acme/checks"
            if project == "mixed":
                layers["analysis"] = {
                    "repository": "desk",
                    "paths": ["support/" + p for p in layers["analysis"]["paths"]],
                }
            self.authenticated("save-project", {"id": project, "layers": layers, "title": project})
            version = next(p["version"] for p in self.request("catalog")["projects"] if p["id"] == project)
            for layer, part in layers.items():
                if part.get("source") != "api":
                    continue
                args = {"project": project, "layer": layer}
                key = self.authenticated("layer-key", args | {"version": version, "action": "issue"})["token"]
                headers = {"HTTP_AUTHORIZATION": "Bearer " + key}
                payload = {
                    "repository": "pipeline",
                    "branch": "main",
                    "commit": "a" * 40,
                    "sequence": 1,
                    "files": {p: (root / p).read_text() for p in part["paths"]},
                }
                self.request("publish", payload, headers=headers, **args)
            # Update just the tests layer. The previous all-layer snapshot must remain readable.
            payload["files"]["tests.atlas"] = payload["files"]["tests.atlas"].replace("42:49", "42:48")
            self.request("publish", payload | {"commit": "b" * 64, "sequence": 2}, headers=headers, **args)
            history = self.request("history", project=project)
            self.assertFalse(history["tags"])
            new, old = [c["sha"] for c in history["commits"]]
            self.assertNotEqual(new, old)
            data = self.request("compare", project=project, leftRevision=old, rightRevision=new)
            self.assertEqual([c["id"] for c in data["changes"]], ["timeout"])
            for side, sha, end in (("left", "a" * 40, "49"), ("right", "b" * 64, "48")):
                source = data[side]["source"]
                self.assertEqual(source["layers"]["tests"]["sha"], sha)
                link = source["references"]["timeout"]["url"]
                self.assertEqual(
                    link, f"https://github.com/acme/checks/blob/{sha}/tests/test_flow.py#L42-L{end}"
                )
                self.assertFalse(source["sources"])
            self.request("compare", project=project, leftRevision="a" * 40, status=404)
            self.state.grant("member", project, "guest")
            self.login()
            hidden = self.request("compare", project=project, leftRevision=old)
            self.assertFalse(hidden["changes"])
            self.assertNotIn("github.com", json.dumps(hidden))
            self.assertEqual(set(hidden["right"]["source"]["layers"]), {"analysis"})
