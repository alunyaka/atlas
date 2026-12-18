"""Contracts for the reviewed feature list and Atlas PR metadata."""

import json
import unittest
from copy import deepcopy
from unittest.mock import patch

from tools.atlas import load
from tools.check_self import DEMO, INVENTORY, ROOT, check_change, check_inventory, check_pull_request
from tools.links import check_python_markers


class InventoryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.model = load(ROOT / DEMO)
        cls.inventory = json.loads(INVENTORY.read_text(encoding="utf-8"))

    def test_removed_requirement_identified(self):
        self.assertEqual(check_inventory(self.inventory, self.model), [])
        copy = deepcopy(self.model)
        del copy["requirements"]["compare_versions"]
        errors = check_inventory(self.inventory, copy)
        self.assertEqual(len(errors), 1)
        self.assertIn("compare_versions", errors[0])

    def test_marker_moves_within_file(self):
        copy = deepcopy(self.model)
        marker = copy["tests"]["css_sources"]["marker"]
        marker["start"] += 1
        marker["end"] += 1
        path = ROOT / marker["path"]
        self.assertLess(marker["end"], len(path.read_text().splitlines()))
        errors = check_python_markers(copy, ROOT)
        self.assertEqual(len(errors), 1)
        self.assertIn("css_sources", errors[0])

    def test_unknown_id_in_pull_request(self):
        errors = check_change("Atlas-Requirements: unknown_id", ["tools/check_self.py"], self.model, self.model)
        self.assertEqual(len(errors), 1)
        self.assertIn("unknown_id", errors[0])

    def test_change_needs_related_model_evidence(self):
        before = deepcopy(self.model)
        before["implements"]["CodeSearch.read"]["handler"] = "previous_handler"
        paths = ["web/code-filter.js", "examples/atlas/filter/code.atlas"]
        body = "Atlas-Requirements: code_filter"
        self.assertEqual(check_change(body, paths, before, self.model), [])
        self.assertTrue(check_change(body, paths[:1], before, self.model))
        self.assertTrue(check_change(body, paths, self.model, self.model))
        self.assertTrue(check_change("Atlas-Requirements: qa_branch", paths, before, self.model))
        self.assertTrue(check_change(body + ", qa_branch", paths, before, self.model))

    def test_documentation_and_maintenance(self):
        self.assertEqual(check_change("", ["docs/spec.md"], self.model, self.model), [])
        paths = ["web/model.js"]
        self.assertTrue(check_change("<!-- Atlas-Requirements: code_filter -->", paths, self.model, self.model))
        self.assertTrue(check_change("Atlas-Maintenance:   ", paths, self.model, self.model))
        self.assertEqual(check_change("Atlas-Maintenance: formatting", paths, self.model, self.model), [])

    def test_unrelated_artifact_and_missing_inventory_symbols(self):
        copy = deepcopy(self.model)
        copy["artifacts"]["Workspace"]["files"].append("web/graph.js")
        errors = check_change("Atlas-Requirements: qa_branch", ["examples/atlas/implementation.atlas"],
                              self.model, copy)
        self.assertIn("qa_branch", " ".join(errors))
        for path in ("web/architecture.js", "tools/service.py"):
            inventory = deepcopy(self.inventory)
            inventory["features"][0]["sources"] = [path + "::missing_handler"]
            self.assertIn("missing_handler", " ".join(check_inventory(inventory, self.model)))

    def test_incomplete_or_duplicate_inventory(self):
        for bad in (None, {}, {"id": "untitled"}, self.inventory["features"][0],
                    {"id": "x", "title": "X", "sources": ["tools/atlas.py"], "gap": ""}):
            copy = deepcopy(self.inventory)
            copy["features"].append(bad)
            self.assertTrue(check_inventory(copy, self.model))
        copy = deepcopy(self.inventory)
        copy["features"] = [f for f in copy["features"] if "code_filter" not in f.get("requirements", [])]
        self.assertIn("code_filter", " ".join(check_inventory(copy, self.model)))

    def test_pull_request_base_and_body(self):
        files = {f.relative_to(ROOT / DEMO).as_posix(): f.read_text() for f in (ROOT / DEMO).rglob("*.atlas")}
        files["atlas.project.json"] = (ROOT / DEMO / "atlas.project.json").read_text()
        files["filter/code.atlas"] = files["filter/code.atlas"].replace("Repo.source", "previous_handler")
        event = {"pull_request": {"base": {"sha": "a" * 40}, "body": "Atlas-Requirements: code_filter"}}

        def git(command, **_):
            if command[1] == "diff":
                return b"web/code-filter.js\x00examples/atlas/filter/code.atlas\x00"
            if command[1] == "ls-tree":
                return "\0".join(files).encode()
            self.assertEqual(command[1], "show")
            return files[command[2].split(":", 1)[1].removeprefix(DEMO)].encode()

        with patch("tools.check_self.subprocess.check_output", side_effect=git):
            self.assertEqual(check_pull_request(event, self.model), [])
            event["pull_request"]["body"] = None
            self.assertTrue(check_pull_request(event, self.model))
            event["pull_request"]["base"]["sha"] = "main"
            with self.assertRaises(ValueError):
                check_pull_request(event, self.model)
