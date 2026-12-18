"""Контракт примера «Сам Atlas» с исходниками и версиями демо."""

import unittest
from collections import Counter
from pathlib import Path

from tools.atlas import load
from tools.check_self import check_test_catalog
from tools.links import check_links, check_python_markers
from tools.migrate import migrate
from tools.service import compare, parse_files


ROOT = Path(__file__).resolve().parents[1]
DEMO = ROOT / "examples/atlas"


class SelfDemoTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.model = load(DEMO)

    def test_test_ranges_match_whole_functions_or_methods(self):
        self.assertEqual(check_links(self.model, ROOT), [])
        self.assertEqual(check_python_markers(self.model, ROOT), [])

    def test_routes_and_sources(self):
        self.assertEqual(migrate(DEMO, check=True), [], "Self-demo files must use Atlas DSL 1.0")
        artifacts = self.model["artifacts"]
        build = self.model["implements"]["BuildFiles.inspect"]
        self.assertEqual((build["source"], build["handler"]), ("tools/check_build.py", "inspect_build"))
        self.assertIn("compose.internal.yaml", artifacts["BuildConfig"]["files"])
        self.assertEqual(build["at"], "BuildConfig")
        self.assertIn("checkBuild", build["calls"])
        paths = {Path(p) for item in artifacts.values() for p in item["files"]}
        self.assertTrue({".py", ".js", ".css"} <= {p.suffix for p in paths})
        for path in paths:
            self.assertTrue((ROOT / path).is_file(), path)
        for module, data in self.model["modules"].items():
            for name, edge in data["transitions"].items():
                with self.subTest(module=module, transition=name):
                    ref = f"{module}.{name}"
                    code = self.model["implements"][ref]
                    self.assertEqual(code["status"], "done")
                    self.assertIn(code["source"], artifacts[code["at"]]["files"])
                    self.assertTrue(edge["path"])
                    self.assertTrue(code["calls"])

    def test_qa_commit_has_separate_audit_proof(self):
        test = self.model["tests"]["qa_commit"]
        scenario = self.model["scenarios"][test["scenario"]]
        rule = self.model["requirements"]["qa_branch"]
        self.assertIn(scenario["id"], rule["scenarios"])
        self.assertEqual(set(scenario["expects"]) - set(test["covers"]), {"audit"})
        audit = self.model["tests"]["qa_commit_audit"]
        self.assertEqual(audit["scenario"], scenario["id"])
        self.assertEqual(audit["covers"], ["audit"])
        self.assertEqual(audit["marker"]["path"], "tests/test_company.py")
        self.assertEqual(audit["marker"]["symbol"], "CompanyTests::test_qa_commit_writes_audit_once")
        for item in (rule, test):
            self.assertTrue(item["annotation"])
            self.assertTrue(item["link"].startswith("https://github.com/alunyaka/atlas/"))
        route = [f'{scenario["use"][step["instance"]]}.{step["transition"]}' for step in scenario["steps"]]
        self.assertEqual(
            route,
            [
                "Session.login",
                "Branch.protected",
                "Branch.create",
                "Branch.open",
                "Branch.forbidden",
                "Branch.save",
                "Branch.repeat",
            ],
        )
        self.assertEqual(self.model["implements"]["Branch.save"]["handler"], "Repo.commit")
        self.assertEqual(self.model["connections"]["push"]["to"], "Origin")

    def test_report_feature_can_be_added_as_one_release(self):
        files = {f.relative_to(DEMO).as_posix(): f.read_text(encoding="utf-8") for f in DEMO.rglob("*.atlas")}
        files["atlas.project.json"] = (DEMO / "atlas.project.json").read_text(encoding="utf-8")
        for layer in ("analysis", "code", "tests"):
            files[f"release/{layer}.atlas"] = 'atlas "1.0"\n'
        before, _ = parse_files(files)
        self.assertEqual(check_links(before, ROOT), [])
        self.assertEqual(check_python_markers(before, ROOT), [])
        self.assertIn("qa_commit", before["tests"])
        changes = compare(before, self.model)
        self.assertEqual({row["op"] for row in changes}, {"added"})
        added = {(row["kind"], row["id"]) for row in changes}
        self.assertLessEqual(
            {
                ("components", "Runs"),
                ("connections", "saveReport"),
                ("requirements", "revision_scope"),
                ("scenarios", "report_revision"),
                ("implements", "Report.store"),
                ("tests", "report_by_sha"),
            },
            added,
        )

    def test_unittest_discovery_matches_catalog(self):
        """Use unittest's own loader as a second source, without running a nested suite."""
        loader = unittest.TestLoader()
        suite = loader.discover(str(ROOT / "tests"), pattern="test_*.py")
        self.assertEqual(loader.errors, [])

        def methods(group):
            for test in group:
                if isinstance(test, unittest.TestSuite):
                    yield from methods(test)
                else:
                    module, cls, method = test.id().rsplit(".", 2)
                    yield f"tests/{module}.py::{cls}::{method}"

        linked = Counter(
            test["marker"]["path"] + "::" + test["marker"]["symbol"]
            for test in self.model["tests"].values() if test.get("runner") == "unittest"
        )
        self.assertEqual(Counter(methods(suite)), linked)
        self.assertEqual(check_test_catalog(self.model, ROOT), [])
