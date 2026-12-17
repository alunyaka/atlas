"""Контракт примера «Сам Atlas» с исходниками и двумя версиями демо."""

import ast
import unittest
from pathlib import Path

from tools.atlas import load
from tools.links import check_links
from tools.service import compare, parse_files


ROOT = Path(__file__).resolve().parents[1]
DEMO = ROOT / "examples/atlas"


class SelfDemoTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.model = load(DEMO)

    def test_test_ranges_match_whole_methods(self):
        # check_links validates the file length. Also catch a shifted method
        # or a refactor that leaves the old lines pointing at another test.
        self.assertEqual(check_links(self.model, ROOT), [])
        seen = set()
        for ref, binding in self.model["tests"].items():
            with self.subTest(test=ref):
                marker = binding["marker"]
                path = ROOT / marker["path"]
                self.assertEqual(path.parent, ROOT / "tests")
                selector = marker["path"], marker["symbol"]
                self.assertNotIn(selector, seen)
                seen.add(selector)
                cls, method = marker["symbol"].split("::")
                tree = ast.parse(path.read_text(encoding="utf-8"))
                ranges = [
                    (fn.lineno, fn.end_lineno)
                    for node in tree.body
                    if isinstance(node, ast.ClassDef) and node.name == cls
                    for fn in node.body
                    if isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)) and fn.name == method
                ]
                self.assertEqual(ranges, [(marker["start"], marker["end"])])

    def test_routes_and_sources(self):
        artifacts = self.model["artifacts"]
        paths = {Path(p) for item in artifacts.values() for p in item["files"]}
        self.assertTrue({".py", ".js", ".css"} <= {p.suffix for p in paths})
        for path in paths:
            self.assertTrue((ROOT / path).is_file(), path)
        for module, data in self.model["modules"].items():
            for name, edge in data["transitions"].items():
                with self.subTest(module=module, transition=name):
                    code = self.model["implements"][f"{module}.{name}"]
                    self.assertIn(code["source"], artifacts[code["at"]]["files"])
                    self.assertTrue(edge["path"])
                    self.assertTrue(code["calls"])

    def test_qa_commit_keeps_audit_gap_visible(self):
        test = self.model["tests"]["qa_commit"]
        scenario = self.model["scenarios"][test["scenario"]]
        rule = self.model["requirements"]["qa_branch"]
        self.assertIn(scenario["id"], rule["scenarios"])
        self.assertEqual(set(scenario["expects"]) - set(test["covers"]), {"audit"})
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
        files = {f.name: f.read_text(encoding="utf-8") for f in DEMO.glob("*.atlas")}
        files["atlas.project.json"] = (DEMO / "atlas.project.json").read_text(encoding="utf-8")
        for layer in ("analysis", "code", "tests"):
            files[f"release-{layer}.atlas"] = 'atlas "0.1"\n'
        before, _ = parse_files(files)
        self.assertEqual(check_links(before, ROOT), [])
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
