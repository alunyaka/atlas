"""DSL 1.0 compatibility, scoped extensions, migration and mixed-source permissions."""

from copy import deepcopy
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from test_company import CompanyCase, ROOT
from tools.atlas import AtlasError, load
from tools.migrate import migrate
from tools.service import compare, redact


KIT = ROOT / "AtlasKit"
QUANTITY = KIT / "examples/quantity"
MANIFEST = "atlas.project.json"
TARGETS = (
    ("component", "Gate", "analysis"),
    ("connection", "visit", "analysis"),
    ("module", "Shop", "analysis"),
    ("requirement", "R1", "analysis"),
    ("scenario", "openShop", "analysis"),
    ("artifact", "Gate", "code"),
    ("implement", "Shop.open", "code"),
    ("test", "shown", "tests"),
)
SAMPLE = '''atlas "1.0"
product Sample "Shop"
component Client "Client" { kind actor }
component Gate "Shop API" {
  kind system subtype "custom.gate" annotation "Entry point" link "https://example.org"
  meta { owner "shop" test true active false count 0 value -1.5 max 9007199254740991
         blank "" tags ["A", "B"] mixedNumbers [1, 2.5, 3e-1] flags [true, false] empty [] }
}
connection visit "View" { from Client to Gate protocol "HTTP" subtype "custom.rpc" meta { owner "shop" } }
input View "View"
module Shop "Store" {
  initial Idle "Idle"
  final Ready "Ready"
  transition open Idle -> Ready on View path visit
  meta { owner "shop" }
}
requirement R1 "Show" {
  priority high text "Open the shop" transitions Shop.open scenarios openShop
  group "Web/Pages" annotation "First page" link "https://example.org" meta { owner "shop" }
}
scenario openShop "Open" {
  priority high given "Shop available"
  use app: Shop
  step view: app.open
  expect accepted "Store shown"
  meta { owner "shop" }
}
artifact Gate { file "shop.py" meta { owner "shop" } }
implement Shop.open {
  status done handler "show" source "shop.py" at Gate call visit "GET /"
  meta { owner "shop" }
}
test shown for openShop {
  level unit target "tests/t.py::test_show - 1:3" covers accepted
  meta { owner "shop" }
}
'''


def snapshot(directory):
    return {p.relative_to(directory).as_posix(): p.read_bytes() for p in directory.rglob("*") if p.is_file()}


class DslV1Tests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory(prefix="Atlas v1 ")
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.model = self.root / "atlas"
        self.model.mkdir()

    def write(self, name, text):
        (self.model / name).write_text(text, encoding="utf-8")

    def test_legacy(self):
        for path, product, test_id, scenario, first in (
            (ROOT / "examples/storefront", "Storefront", "add_to_korzina", "shopping", "open"),
            (ROOT / "examples/helpdesk/atlas", "Helpdesk", "regular", "routine_case", "accept"),
            (QUANTITY / "atlas", "Quantities", "zeroRejected", "zeroQuantity", "rejectZero"),
        ):
            with self.subTest(project=path):
                before = load(path)
                self.assertEqual(before["product"]["id"], product)
                self.assertEqual(before["tests"][test_id]["scenario"], scenario)
                self.assertIn("marker", before["tests"][test_id])
                self.assertEqual(before["scenarios"][scenario]["steps"][0]["transition"], first)
                target = self.root / path.parent.name / path.name
                shutil.copytree(path, target)
                for file in target.rglob("*.atlas"):
                    original = file.read_bytes()
                    self.assertIn(b'atlas "0.1"', original)
                    file.write_bytes(original.replace(b'atlas "0.1"', b'atlas "1.0"', 1))
                self.assertEqual(load(target), before)

    def test_versions(self):
        legacy = '''atlas "0.1"
product extend "Legacy"
input namespace "Open"
module meta "Old names" { initial subtype "Start" }
'''
        self.write("main.atlas", legacy)
        self.write("extension.atlas", 'atlas "1.0"\nextend module meta { meta { count 1 } }')
        model = load(self.model)
        self.assertEqual(model["modules"]["meta"]["initial"], "subtype")
        self.assertEqual(model["modules"]["meta"]["extensions"][0]["meta"], {"count": 1})
        self.write("main.atlas", legacy.replace("0.1", "1.0"))
        self.assertEqual(load(self.model), model)
        for version, item in (
            ("1.1", ""),
            ("0.1", "extend module meta { meta { count 1 } }"),
            ("0.1", 'component B "B" { kind system meta { active true } }'),
            ("0.1", 'component B "B" { kind system subtype "custom.gate" }'),
        ):
            with self.subTest(version=version, item=item):
                self.write("extension.atlas", f'atlas "{version}"\n{item}')
                with self.assertRaisesRegex(AtlasError, r"extension\.atlas:[12]:"):
                    load(self.model)

    def test_metadata(self):
        self.write("main.atlas", SAMPLE)
        model = load(self.model)
        for kind, name, _ in TARGETS:
            self.assertEqual(model[kind + "s"][name]["meta"]["owner"], "shop")
        gate = model["components"]["Gate"]
        self.assertEqual((gate["kind"], gate["subtype"]), ("system", "custom.gate"))
        visit = model["connections"]["visit"]
        self.assertEqual((visit["protocol"], visit["subtype"]), ("HTTP", "custom.rpc"))
        self.assertEqual(model["requirements"]["R1"]["group"], ["Web", "Pages"])
        self.assertNotIn("meta", model["components"]["Client"])
        self.assertNotIn("subtype", model["components"]["Client"])
        self.assertEqual(gate["meta"], {
            "owner": "shop", "test": True, "active": False, "count": 0, "value": -1.5,
            "max": 9007199254740991, "blank": "", "tags": ["A", "B"],
            "mixedNumbers": [1, 2.5, 0.3], "flags": [True, False], "empty": [],
        })
        self.assertIs(gate["meta"]["active"], False)
        self.assertIs(type(gate["meta"]["count"]), int)

    def test_invalid_metadata(self):
        bad_properties = (
            "", "x 1 x 1", "x 1, y 2", "x null", "x truefalse", "x NaN", "x 01",
            "x 1e999", "x -9007199254740992", "x 9007199254740992", "x 1e-999",
            "x [true, 1]", 'x ["a", false]', "x [[1]]", "x [0,]", "x [0 1]",
            "__proto__ 1", "constructor 1", "prototype 1",
        )
        bad_fields = (
            'subtype ""', 'meta { x 1 } subtype "late"', "meta { x 1 } meta { y 2 }",
            'annotation "first" subtype "late"', 'unknown "value"',
        )
        for field in [f"meta {{ {x} }}" for x in bad_properties] + list(bad_fields):
            with self.subTest(field=field):
                self.write("bad.atlas", 'atlas "1.0"\nproduct P "P"\ncomponent X "X" { kind system ' + field + " }")
                with self.assertRaisesRegex(AtlasError, r"bad\.atlas:3:"):
                    load(self.model)

    def test_extensions(self):
        self.write("main.atlas", SAMPLE)
        text = 'atlas "1.0"\n' + "".join(
            f'extend {kind} {name} {{ meta {{ owner "other" }} }}\n' for kind, name, _ in TARGETS
        )
        self.write("a.atlas", text)
        self.write("z.atlas", '''atlas "1.0"
extend component Gate { meta { risk 2 } }
extend component Gate namespace audit { meta { owner "security" } }
''')
        model = load(self.model)
        for kind, name, layer in TARGETS:
            row = model[kind + "s"][name]
            self.assertEqual(row["meta"]["owner"], "shop")
            defaults = [e for e in row["extensions"] if e["namespace"] == "default"]
            expected = {"owner": "other", "risk": 2} if kind == "component" else {"owner": "other"}
            self.assertEqual(defaults, [{"layer": layer, "namespace": "default", "meta": expected}])
        self.assertIn({"layer": "analysis", "namespace": "audit", "meta": {"owner": "security"}},
                      model["components"]["Gate"]["extensions"])
        (self.model / "a.atlas").rename(self.model / "zz.atlas")
        self.assertEqual(load(self.model), model)

    def test_invalid_extensions(self):
        self.write("main.atlas", SAMPLE)
        for declaration in (
            "module Unknown { meta { a 1 } }",
            "implement Shop.missing { meta { a 1 } }",
            "module Shop { meta { a 1 } } extend module Shop { meta { a 1 } }",
            'component Gate { subtype "other" meta { a 1 } }',
            "implement Shop.open { status planned }",
            "scenario openShop { step view: app.open }",
            "input View { meta { a 1 } }",
            "component Gate namespace constructor { meta { a 1 } }",
        ):
            with self.subTest(declaration=declaration):
                self.write("invalid.atlas", 'atlas "1.0"\nextend ' + declaration)
                with self.assertRaisesRegex(AtlasError, r"invalid\.atlas:2:"):
                    load(self.model)

    def test_layers(self):
        shutil.copytree(QUANTITY / "atlas-v1", self.model, dirs_exist_ok=True)
        manifest = json.loads((self.model / MANIFEST).read_text())
        layers = manifest["layers"]
        model = load(self.model)
        self.assertEqual(model["components"]["Validator"]["extensions"], [
            {"layer": "code.security", "namespace": "security", "meta": {"review": "required"}}
        ])
        self.write("security.atlas", 'atlas "1.0"\nextend component Validator namespace security '
                   '{ meta { review "required" } }')
        self.assertEqual(load(self.model), model)
        for name in ("code.", "extra.audit", "code.default", "tests.audit.more", "analysis.__proto__",
                     "code.constructor", "tests.prototype", "code.риск", "code." + "a" * 59):
            with self.subTest(layer=name):
                renamed = {name if k == "code.security" else k: v for k, v in layers.items()}
                self.write(MANIFEST, json.dumps(manifest | {"layers": renamed}))
                with self.assertRaisesRegex(AtlasError, r"atlas\.project\.json"):
                    load(self.model)
        for layer, text in (
            ("code.security", 'atlas "0.1"'),
            ("code.security", 'atlas "1.0"\nartifact Validator { file "extra.py" }'),
            ("code.security", 'atlas "1.0"\nextend component Validator namespace other { meta { a 1 } }'),
            ("code.security", 'atlas "1.0"\nextend test zeroRejected { meta { a 1 } }'),
            ("tests.audit", 'atlas "1.0"\nextend implement Quantity.rejectZero { meta { a 1 } }'),
            ("analysis.audit", 'atlas "1.0"\nextend artifact Validator { meta { a 1 } }'),
        ):
            with self.subTest(layer=layer, text=text):
                renamed = {layer if k == "code.security" else k: v for k, v in layers.items()}
                self.write(MANIFEST, json.dumps(manifest | {"layers": renamed}))
                self.write("security.atlas", text)
                with self.assertRaisesRegex(AtlasError, r"security\.atlas"):
                    load(self.model)
        self.write("security.atlas", 'atlas "1.0"\nextend component Validator { meta { a 1 } }')
        self.write("other.atlas", 'atlas "1.0"\nextend component Validator { meta { a 1 } }')
        layers["analysis.security"] = ["other.atlas"]
        self.write(MANIFEST, json.dumps(manifest))
        with self.assertRaisesRegex(AtlasError, r"security\.a\b"):
            load(self.model)

    def test_redaction(self):
        shutil.copytree(QUANTITY / "atlas-v1", self.model, dirs_exist_ok=True)
        manifest = json.loads((self.model / MANIFEST).read_text())
        manifest["layers"]["tests.audit"] = ["audit.atlas"]
        self.write(MANIFEST, json.dumps(manifest))
        self.write("audit.atlas", 'atlas "1.0"\nextend component Validator { meta { flag "qa-only" } }')
        before = load(self.model)
        original = deepcopy(before)
        restricted = 'atlas "1.0"\nextend component Validator { meta { review "private" active true flags [false] } }'
        self.write("security.atlas", restricted)
        after = load(self.model)
        changes = compare(before, after)
        self.assertEqual([(x["kind"], x["id"], x["op"]) for x in changes],
                         [("components", "Validator", "changed")])
        for code, tests in (("none", "none"), ("none", "read"), ("read", "none"), ("read", "read")):
            with self.subTest(code=code, tests=tests):
                access = {"analysis": "read", "code": code, "code.security": code, "tests": tests, "tests.audit": tests}
                visible = redact(after, access)
                validator = visible["components"]["Validator"]
                self.assertEqual(validator["meta"]["owner"], "catalog")
                self.assertEqual(validator["subtype"], "python.function")
                self.assertEqual("private" in json.dumps(visible), code == "read")
                self.assertEqual("qa-only" in json.dumps(visible), tests == "read")
                diff = compare(redact(before, access), visible)
                self.assertEqual([x["id"] for x in diff], ["Validator"] if code == "read" else [])
                self.assertEqual("private" in json.dumps(diff), code == "read")
                self.assertEqual("qa-only" in json.dumps(diff), code == tests == "read")
                self.assertEqual(bool(visible["tests"]), tests == "read")
                self.assertEqual(bool(visible["implements"]), code == "read")
        self.assertEqual(before, original)
        # A Python equality check alone misses both changes, including the nested one.
        for old, new in (("true", "1"), ("[false]", "[0]")):
            self.write("security.atlas", restricted.replace(old, new))
            changed = load(self.model)
            self.assertEqual([c["id"] for c in compare(after, changed)], ["Validator"])
            guest = {"analysis": "read", "code": "none", "tests": "none"}
            self.assertEqual(compare(redact(after, guest), redact(changed, guest)), [])

    def cli(self, command, *args, tools=ROOT / "tools", fail=False):
        result = subprocess.run(
            [sys.executable, "-B", "-S", tools / "agent.py", command, "--model", self.model, "--json", *args],
            cwd=self.root, text=True, encoding="utf-8", timeout=15, capture_output=True,
        )
        if fail:
            self.assertNotEqual(result.returncode, 0, result.stdout)
            self.assertTrue(result.stderr.strip())
            self.assertNotIn("Traceback", result.stderr)
            return result.stderr
        self.assertEqual(result.returncode, 0, result.stderr)
        return json.loads(result.stdout)

    def test_cli(self):
        shutil.copytree(QUANTITY / "atlas-v1", self.model, dirs_exist_ok=True)
        portable = shutil.copytree(KIT / "tools", self.root / "kit tools")
        for tools in (ROOT / "tools", portable):
            with self.subTest(tools=tools):
                self.assertEqual(self.cli("validate", tools=tools)["status"], "ok")
                for selector, query in (
                    ("--meta", "security.review=required"),
                    ("--meta", "owner=catalog"),
                    ("--meta", "owner"),
                    ("--subtype", "python.function"),
                ):
                    results = self.cli("search", selector, query, tools=tools)["items"]
                    self.assertEqual([(row["kind"], row["id"]) for row in results], [("component", "Validator")])
                for query in ("review=required", "security.review=absent"):
                    self.assertEqual(self.cli("search", "--meta", query, tools=tools)["items"], [])
                detail = self.cli("context", "component:Validator", "--limit", "1", tools=tools)["items"][0]
                self.assertEqual(detail["subtype"], "python.function")
                self.assertEqual(detail["meta"], {"owner": "catalog", "tags": ["quantity", "validation"]})
                self.assertEqual(detail["extensions"], [
                    {"layer": "code.security", "namespace": "security", "meta": {"review": "required"}}
                ])
                self.assertRegex(detail["extension_locations"]["security.review"], r"^security\.atlas:\d+$")
        self.write("security.atlas", 'atlas "1.0"\nextend component Validator { meta { flag true flags [false] } }')
        for key, count in (("flag=true", 1), ("flag=1", 0), ("flags=[false]", 1), ("flags=[0]", 0)):
            self.assertEqual(self.cli("search", "--meta", "security." + key)["total"], count)

    def test_migration(self):
        shutil.copytree(QUANTITY / "atlas", self.model, dirs_exist_ok=True)
        manifest = json.loads((QUANTITY / "atlas-v1" / MANIFEST).read_text())
        del manifest["layers"]["code.security"]
        (self.model / "nested").mkdir()
        (self.model / "tests.atlas").rename(self.model / "nested/tests.atlas")
        manifest["layers"]["tests"] = ["nested/tests.atlas"]
        self.write(MANIFEST, json.dumps(manifest))
        self.write("domain.atlas", (self.model / "domain.atlas").read_text().replace('"0.1"', '"1.0"', 1))
        file = self.model / "architecture.atlas"
        prefix = b'# atlas "0.1"\r\n\r\n'
        file.write_bytes(prefix + file.read_bytes().replace(b"\n", b"\r\n"))
        before = snapshot(self.model)
        original = load(self.model)
        expected = dict(before)
        for name, data in before.items():
            if name.endswith(".atlas"):
                comment = prefix if name == file.name else b""
                expected[name] = comment + data[len(comment):].replace(b'atlas "0.1"', b'atlas "1.0"', 1)
        steps = [{"kind": "migration", "id": path, "before": "0.1", "after": "1.0"}
                 for path in sorted(expected) if expected[path] != before[path]]
        for args in (("--check",), ("--dry-run",), ("--to", "1.0", "--dry-run")):
            with self.subTest(args=args):
                self.assertEqual(self.cli("migrate", *args)["items"], steps)
                self.assertEqual(snapshot(self.model), before)
        self.assertEqual(self.cli("migrate", "--to", "1.0")["items"], steps)
        self.assertEqual(snapshot(self.model), expected)
        self.assertEqual(load(self.model), original)
        self.assertEqual(self.cli("migrate", "--to", "1.0")["items"], [])
        self.assertEqual(snapshot(self.model), expected)

    def test_migration_failure(self):
        shutil.copytree(QUANTITY / "atlas", self.model, dirs_exist_ok=True)
        original = snapshot(self.model)
        for args in ((), ("--to", "1.1"), ("--check", "--dry-run")):
            self.cli("migrate", *args, fail=True)
            self.assertEqual(snapshot(self.model), original)
        broken = original["tests.atlas"].replace(b"covers rejected", b"covers missing")
        (self.model / "tests.atlas").write_bytes(broken)
        before = snapshot(self.model)
        self.assertIn("tests.atlas", self.cli("migrate", "--to", "1.0", fail=True))
        self.assertEqual(snapshot(self.model), before)
        (self.model / "tests.atlas").write_bytes(original["tests.atlas"])
        link = self.model / "other.atlas"
        link.symlink_to("domain.atlas")
        with self.assertRaises(ValueError):
            migrate(self.model, "1.0")
        link.unlink()
        self.assertEqual(snapshot(self.model), original)

        real_replace = os.replace
        calls = 0

        def fail_second(src, dest):
            nonlocal calls
            calls += 1
            if calls == 2:
                raise OSError("simulated failure after the first rename")
            real_replace(src, dest)

        with patch("tools.migrate.os.replace", side_effect=fail_second), self.assertRaisesRegex(OSError, "simulated"):
            migrate(self.model, "1.0")
        self.assertEqual(snapshot(self.model), original)


class DslV1ApiTests(CompanyCase):
    project = "vone"
    security = 'atlas "1.0"\nextend module Work { meta { review "restricted" } }\n'

    def configure(self, *api):
        self.state.admin("member")
        self.login()
        source = ROOT / "examples/helpdesk/atlas"
        files = json.loads((source / MANIFEST).read_text())["layers"]
        files["code.security"] = ["security.atlas"]
        layers = {}
        self.payloads = {}
        for layer, paths in files.items():
            if layer in api:
                layers[layer] = {"source": "api", "repository": "shared", "base": "main", "paths": paths}
                self.payloads[layer] = {
                    path: self.security if path == "security.atlas" else (source / path).read_text()
                    for path in paths
                }
            else:
                layers[layer] = {"source": "git", "repository": "desk", "paths": ["support/" + p for p in paths]}
        result = self.authenticated("save-project", {"id": self.project, "title": "Helpdesk", "layers": layers})
        self.assertCountEqual(result["pending"], api)
        self.tokens = {}
        for layer in api:
            version = next(p["version"] for p in self.request("catalog")["projects"] if p["id"] == self.project)
            key = {"project": self.project, "version": version, "layer": layer, "action": "issue"}
            self.tokens[layer] = self.authenticated("layer-key", key)["token"]
        self.state.admin("member", False)
        self.state.grant("member", self.project, "developer")
        self.login()

    def publish(self, layer, *, token=None, files=None, seq=1, status=200):
        payload = {
            "branch": "main", "repository": "shared", "commit": f"{seq:040x}", "sequence": seq,
            "files": self.payloads[layer] if files is None else files,
        }
        headers = {"HTTP_AUTHORIZATION": "Bearer " + (token or self.tokens[layer])}
        return self.request("publish", payload, headers=headers, project=self.project, layer=layer, status=status)

    def test_publish(self):
        self.configure("tests", "code.security")
        self.publish("code.security", token=self.tokens["tests"], status=401)
        self.assertEqual(self.publish("tests")["status"], "waiting")
        revision = self.publish("code.security")["revision"]
        data = self.request("workspace", project=self.project)
        self.assertEqual(data["source"]["revision"], revision)
        self.assertEqual(data["source"]["access"]["code"], "edit")
        self.assertEqual(data["source"]["access"]["code.security"], "read")
        self.assertEqual(data["model"]["modules"]["Work"]["extensions"], [
            {"layer": "code.security", "namespace": "security", "meta": {"review": "restricted"}}
        ])
        invalid = {"security.atlas": self.security.replace("Work", "Missing")}
        self.publish("code.security", seq=2, files=invalid, status=422)
        self.assertEqual(self.request("workspace", project=self.project)["source"]["revision"], revision)
        self.state.grant("member", self.project, "guest")
        self.login()
        guest = self.request("workspace", project=self.project)
        self.assertNotIn("extensions", guest["model"]["modules"]["Work"])
        self.assertNotIn("restricted", json.dumps(guest))
        self.assertNotIn("security.atlas", json.dumps(guest))
        self.assertNotIn("code.security", guest["source"]["layers"])

    def test_edit(self):
        # The API owns code. The same developer can still edit the Git extension in a branch.
        work = self.state.home.parent / "work"
        (work / "support/security.atlas").write_text(self.security, encoding="utf-8")
        for command in (("add", "support/security.atlas"), ("commit", "-qm", "Add extension"),
                        ("push", "-q", str(work.parent / "origin.git"), "HEAD:refs/heads/main")):
            subprocess.run(
                ["git", "-c", "core.hooksPath=/dev/null", "-c", "user.name=QA",
                 "-c", "user.email=qa@example.org", *command],
                cwd=work, check=True, capture_output=True,
                env={"PATH": os.environ["PATH"], "HOME": str(work.parent)},
            )
        self.configure("code")
        self.publish("code")
        initial = self.request("workspace", project=self.project)
        source = initial["source"]
        self.assertEqual(source["access"]["code"], "read")
        self.assertEqual(source["access"]["code.security"], "edit")
        start = {"revision": source["revision"], "layout": source["layout"]}
        branch = self.authenticated("create", start, project=self.project)["branch"]
        target = {"project": self.project, "branch": branch}
        name = "desk/support/security.atlas"
        self.assertEqual(self.request("files", **target)["files"], {name: self.security})
        attempt = {"api.code/implementation.atlas": "bad"}
        self.authenticated("commit", start | {"changes": attempt, "message": "Forbidden"}, status=403, **target)
        changed = self.security.replace("restricted", "reviewed")
        body = start | {"changes": {name: changed}, "message": "Finish review"}
        preview = self.authenticated("validate", body, **target)["model"]
        self.assertEqual(preview["modules"]["Work"]["extensions"][0]["meta"], {"review": "reviewed"})
        self.assertEqual(self.request("files", **target)["files"][name], self.security)
        revision = self.authenticated("commit", body, **target)["revision"]
        self.assertNotEqual(revision, start["revision"])
        self.assertEqual(self.request("files", **target)["files"][name], changed)
        self.assertEqual(self.request("workspace", **target)["model"], preview)
        diff = self.request("compare", project=self.project, rightBranch=branch)["changes"]
        self.assertEqual(diff, compare(initial["model"], preview))
        self.assertEqual([(item["kind"], item["id"], item["op"]) for item in diff],
                         [("modules", "Work", "changed")])
        self.state.grant("member", self.project, "guest")
        self.login()
        self.request("files", **target, status=403)
        guest = self.request("compare", project=self.project, rightBranch=branch)
        self.assertEqual(guest["changes"], [])
        for secret in ("restricted", "reviewed", "security.atlas"):
            self.assertNotIn(secret, json.dumps(guest))
