"""Disconnected package analysis on Atlas and small, intentionally synthetic fixtures."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from tools.lens.core import Graph
from tools.lens.packages import collect, search


ROOT = Path(__file__).resolve().parents[1]


def snapshot(files):
    graph = Graph()
    for key in files:
        graph.node("file:" + key, "file", key, key)
    collect(files, graph)
    return dict(schema="atlas-scan/1", revision="a" * 40, repo="sample", profile="default", **graph.result())


def entries(doc, kind="package"):
    return [item for item in doc["nodes"] if item["kind"] == kind]


class PackageTests(unittest.TestCase):
    def test_atlas_targets(self):
        plugin = "plugins/ad_saml/"
        counts = {"requirements.txt": 2, plugin + "requirements.txt": 4,
                  "examples/helpdesk/requirements-dev.txt": 1, "web/package.json": 0}
        files = {path: (ROOT / path).read_text(encoding="utf-8")
                 for path in (*counts, "Dockerfile", plugin + "__init__.py")}
        doc = snapshot(files)
        self.assertEqual(doc["issues"], [])
        self.assertEqual({m["path"]: m["declarations"] for m in entries(doc, "manifest")}, counts)
        packages = {item["name"]: item for item in entries(doc)}
        self.assertEqual(len(packages), 7)
        self.assertTrue(packages["pytest"]["testOnly"])
        self.assertIsNone(packages["xmlsec"]["version"])
        self.assertEqual(packages["xmlsec"]["line"], 2)
        self.assertEqual(search(doc, "xmlsec", profile="runtime")["total"], 0)
        xmlsec, = search(doc, "xmlsec", profile="saml")["items"]
        self.assertIn(["image:Dockerfile::saml", "image:Dockerfile::saml-packages",
                       "manifest:" + plugin + "requirements.txt", xmlsec["id"]], xmlsec["paths"])
        for target in ("saml", "runtime"):
            self.assertEqual(search(doc, "gunicorn", profile=target)["total"], 1)
        self.assertTrue(any(e["kind"] == "launches" and e["target"] == packages["gunicorn"]["id"]
                            for e in doc["edges"]))
        self.assertTrue(any(e.get("namespace") == "onelogin" and e["target"] == packages["python3-saml"]["id"]
                            for e in doc["edges"]))

    def test_requirements(self):
        doc = snapshot({"requirements.txt": """--index-url https://private.example?token=hidden
-r requirements/base.in
-c constraints.txt
-r ../outside.txt
""", "requirements/base.in": """-r ../requirements.txt
My_lib[web,sql]>=1,<2 ; python_version < "3.13"
bad @ https://private.example/hidden
""", "constraints.txt": "My_lib==1.3\n"})
        self.assertTrue(doc["partial"])
        self.assertTrue(any("Цикл" in warning["reason"] for warning in doc["issues"]))
        self.assertTrue(any(edge["kind"] == "includes" for edge in doc["edges"]))
        self.assertNotIn("hidden", json.dumps(doc))
        pkg, = entries(doc)
        self.assertEqual((pkg["name"], pkg["extras"], pkg["marker"]),
                         ("my-lib", ["sql", "web"], 'python_version < "3.13"'))
        self.assertIsNone(pkg["version"])
        self.assertIsNone(pkg["direct"])
        constraint, = entries(doc, "constraint")
        self.assertEqual(constraint["requested"], "==1.3")

    def test_python_locks(self):
        project = {"pyproject.toml": '[project]\ndependencies = ["example>=1,<2"]'}
        for lock in ("uv.lock", "poetry.lock"):
            versions = []
            for selected in ("1.0", "1.9", "2.1", None):
                files = dict(project)
                if selected:
                    files[lock] = ('[[package]]\nname = "example"\nversion = "' + selected +
                                   '"\ndependencies = [{name="support"}]\n'
                                   '[[package]]\nname = "support"\nversion = "3.0"')
                doc = snapshot(files)
                declaration, = [p for p in entries(doc) if p["evidence"] == "declaration"]
                versions.append(declaration["resolved"])
                self.assertEqual(declaration["requested"], ">=1,<2")
                self.assertEqual(doc["partial"], selected == "2.1")
                if selected:
                    self.assertTrue(any(edge["kind"] == "depends" for edge in doc["edges"]))
            self.assertEqual(versions, ["1.0", "1.9", None, None])

    def test_workspace(self):
        files = {
            "package.json": json.dumps({"dependencies": {"a": "^1", "b": "^1"}, "workspaces": ["web/*"]}),
            "web/app/package.json": json.dumps({
                "devDependencies": {"tools": "*"}, "optionalDependencies": {"preview": "*"},
                "peerDependencies": {"peer": "*"}}),
            "package-lock.json": json.dumps({"lockfileVersion": 3, "packages": {
                "": {}, "web/app": {},
                "node_modules/a": {"version": "1.3.0", "dependencies": {"shared": "1"}},
                "node_modules/b": {"version": "1.2.0", "dependencies": {"shared": "2"}},
                "node_modules/shared": {"version": "1.0.3"},
                "node_modules/b/node_modules/shared": {"version": "2.0.0"},
                "node_modules/tools": {"version": "8.3.0", "dev": True}}})}
        doc = snapshot(files)
        self.assertFalse(doc["partial"])
        workspace = {p["scope"]: p for p in entries(doc) if p["path"] == "web/app/package.json"}
        self.assertEqual(set(workspace), {"dev", "optional", "peer"})
        self.assertEqual(workspace["dev"]["resolved"], "8.3.0")
        packages = {p["id"]: p for p in entries(doc)}
        chains = {packages[e["source"]]["name"]: packages[e["target"]]["version"]
                  for e in doc["edges"] if e["kind"] == "depends"}
        self.assertEqual(chains, {"a": "1.0.3", "b": "2.0.0"})
        self.assertEqual(search(doc, "shared", version=">=2")["total"], 1)
        self.assertTrue(all(not p["direct"] for p in search(doc, "shared")["items"]))

    def test_maven_export(self):
        deps = [{"id": key, "name": name, "version": "1.2", "group": "org.example",
                 "ecosystem": "maven", "direct": key == "app", "dependencies": [child]}
                for key, name, child in [("app", "app_3", "lib"), ("lib", "util_3", "app")]]
        doc = snapshot({
            "atlas-dependencies.json": json.dumps({"schema": "atlas-dependencies/1", "profile": "prod",
                                                   "service": "shop", "owner": "orders", "packages": deps}),
            "pom.xml": "<project><dependencies>" + "".join(
                f"<dependency><groupId>org.example</groupId><artifactId>app_{binary}</artifactId>"
                "<version>1.2</version><classifier>tests</classifier><scope>test</scope></dependency>"
                for binary in ("2.13", "3")) + "</dependencies></project>"})
        self.assertFalse(doc["partial"])
        maven = [p for p in entries(doc) if p["path"] == "pom.xml"]
        self.assertEqual({p["scalaBinary"] for p in maven}, {"2.13", "3"})
        self.assertTrue(all(p["testOnly"] and p["classifier"] == "tests" for p in maven))
        util, = search(doc, "util", service="shop", owner="orders", profile="prod")["items"]
        self.assertTrue(util["pathsTruncated"])
        self.assertTrue(any(len(chain) == 3 for chain in util["paths"]))
        self.assertEqual(search(doc, owner="other")["total"], 0)

    def test_bills(self):
        sha = "f" * 64
        cdx = {"bomFormat": "CycloneDX", "metadata": {"component": {
            "bom-ref": "app", "hashes": [{"alg": "SHA-256", "content": sha}]}},
            "components": [{"bom-ref": "a", "purl": "pkg:pypi/a@1.2"}, {"bom-ref": "b", "name": "b"}],
            "dependencies": [{"ref": "app", "dependsOn": ["a"]}, {"ref": "a", "dependsOn": ["b"]}]}
        spdx = {"spdxVersion": "SPDX-2.3", "documentDescribes": ["root"], "packages": [
            {"SPDXID": "root", "checksums": [{"algorithm": "SHA256", "checksumValue": sha}]},
            {"SPDXID": "a", "name": "a", "versionInfo": "1.2", "externalRefs": [
                {"referenceType": "purl", "referenceLocator": "pkg:pypi/a@1.2"}]},
            {"SPDXID": "b", "name": "b"}],
            "relationships": [{"spdxElementId": "a", "relationshipType": "DEPENDS_ON",
                               "relatedSpdxElement": "b"}]}
        for bill in (cdx, spdx):
            doc = snapshot({"sbom.json": json.dumps(bill)})
            self.assertFalse(doc["partial"])
            self.assertTrue(any(e["kind"] == "depends" for e in doc["edges"]))
            self.assertEqual({p["artifactDigest"] for p in entries(doc)}, {"sha256:" + sha})
            self.assertEqual(search(doc, "pkg:pypi/a")["items"][0]["resolved"], "1.2")
        del cdx["metadata"]
        doc = snapshot({"bom.json": json.dumps(cdx)})
        self.assertTrue(doc["partial"])
        self.assertTrue(all(p["artifactDigest"] is None for p in entries(doc)))

    def test_docker_copy(self):
        doc = snapshot({"requirements.txt": "shared==1.0", "requirements-extra.txt": "extra==2.0",
                        "Dockerfile": """FROM python AS base
COPY requirements.txt .
RUN pip install -r requirements.txt
FROM base AS extra
COPY requirements-extra.txt /extra.txt
RUN pip install --target=/pkg -r /extra.txt
FROM base AS regular
FROM base AS bundle
COPY --from=extra /pkg/ /pkg/
"""})
        self.assertFalse(doc["partial"])
        self.assertEqual(search(doc, "extra", profile="regular")["total"], 0)
        package, = search(doc, "shared", profile="bundle")["items"]
        self.assertEqual(package["paths"], [["image:Dockerfile::bundle", "image:Dockerfile::base",
                                            "manifest:requirements.txt", package["id"]]])

    def test_untrusted(self):
        cases = {
            "pom.xml": '<!DOCTYPE project [<!ENTITY x SYSTEM "file:///hidden">]><project>&x;</project>',
            "package.json": '{"dependencies":{"dep":"https://hidden@example"}}',
            "web/package.json": '{"name":"x","name":"hidden"}',
            "sbom.json": '{"bomFormat":"CycloneDX","components":[{"bom-ref":["hidden"]}]}',
            "atlas-dependencies.json": '{"schema":"atlas-dependencies/1","packages":[{"id":"hidden"}]}',
            "uv.lock": '[[package]]\nname="hidden"\nversion={}',
            "pyproject.toml": '[project]\ndependencies = ["pkg @ git+https://hidden"]',
            "poetry.lock": "???hidden",
        }
        for path, content in cases.items():
            with self.subTest(path=path):
                doc = snapshot({path: content, "requirements.txt": "ok==1"})
                self.assertTrue(doc["partial"])
                self.assertNotIn("hidden", json.dumps(doc))
                self.assertTrue(any(p["name"] == "ok" for p in entries(doc)))

    def test_query(self):
        graph = {"schema": "atlas-dependencies/1", "profile": "server", "packages": [
            {"id": str(i), "ecosystem": "pypi", "name": "demo-" + str(i), "version": f"1.{i}.0"}
            for i in range(4)]}
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "test snapshot.json"
            path.write_text(json.dumps(snapshot({"atlas-dependencies.json": json.dumps(graph)})))
            command = [sys.executable, "-B", "-S", "-m", "tools.lens", "packages", "demo", "--json",
                       "--snapshot", str(path), "--version", ">=1.1,<1.3", "--profile", "server"]
            pages = []
            for offset in ("0", "1"):
                raw = subprocess.check_output(command + ["--limit", "1", "--offset", offset],
                                              cwd=ROOT, timeout=20)
                pages.append(json.loads(raw))
            self.assertEqual([page["next_offset"] for page in pages], [1, None])
            self.assertEqual([page["items"][0]["version"] for page in pages], ["1.1.0", "1.2.0"])
            bad = subprocess.run(command + ["--limit", "0"], cwd=ROOT, capture_output=True, timeout=20)
            self.assertEqual(bad.returncode, 2)
            self.assertNotIn(b"Traceback", bad.stderr)

            (Path(tmp) / "requirements.txt").write_text("demo==1")
            sub = Path(tmp) / "qa"
            sub.mkdir()
            (sub / "requirements.txt").write_text("demo==2")
            local = command[:8] + ["--repo", tmp, "--root", "qa", "--worktree"]
            doc = json.loads(subprocess.check_output(local, cwd=ROOT, timeout=20))
            self.assertEqual([item["path"] for item in doc["items"]], ["qa/requirements.txt"])
            bad = subprocess.run(command + ["--worktree"], cwd=ROOT, capture_output=True, timeout=20)
            self.assertEqual(bad.returncode, 2)

    def test_other_locks(self):
        manifest = json.dumps({"dependencies": {"@company/api": "^1.0.0"}})
        berry = '''__metadata:
  version: 8
"@company/api@npm:^1.0.0":
  version: 1.1.0
  dependencies:
    util: "npm:^2.0.0"
"util@npm:^2.0.0":
  version: 2.2.0
'''
        classic = '''# yarn lockfile v1
"@company/api@^1.0.0":
  version "1.1.0"
  resolved "https://private.example/hidden"
  dependencies:
    util "^2.0.0"
util@^2.0.0, util@^2.1.0:
  version "2.2.0"
'''
        pnpm = '''lockfileVersion: '9.0'
importers:
  .:
    dependencies:
      '@company/api':
        specifier: ^1.0.0
        version: 1.1.0(peer@2.0.0)
packages:
  '@company/api@1.1.0':
    resolution: {integrity: hidden}
  util@2.2.0: {}
snapshots:
  '@company/api@1.1.0(peer@2.0.0)':
    dependencies:
      util: 2.2.0
  util@2.2.0: {}
'''
        for path, body in (("pnpm-lock.yaml", pnpm), ("yarn.lock", classic), ("yarn.lock", berry)):
            with self.subTest(path=path):
                doc = snapshot({"package.json": manifest, path: body})
                self.assertFalse(doc["partial"], doc["issues"])
                self.assertNotIn("hidden", json.dumps(doc))
                pkg, = [x for x in entries(doc) if x["evidence"] == "declaration"]
                self.assertEqual(pkg["resolved"], "1.1.0")
                util, = search(doc, "util")["items"]
                self.assertIs(util["direct"], False)
                self.assertEqual(util["version"], "2.2.0")
                self.assertTrue(any(pkg["id"] in chain for chain in util["paths"]))
        for locks in ({"pnpm-lock.yaml": "lockfileVersion: '17.0'"},
                      {"pnpm-lock.yaml": pnpm, "yarn.lock": berry},
                      {"yarn.lock": classic.replace("^1.0.0", "^5.0.0")}):
            doc = snapshot({"package.json": manifest, **locks})
            self.assertTrue(doc["partial"])
            pkg, = [x for x in entries(doc) if x["evidence"] == "declaration"]
            self.assertIsNone(pkg["resolved"])
