"""Static test discovery and the developer catalog in Atlas's own model."""

import unittest
from collections import Counter
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory

from tools.check_self import browser_entrypoints, check_test_catalog, unittest_methods
from tools.links import check_python_markers, marker


class TestCatalogTests(unittest.TestCase):
    def setUp(self):
        work = TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.root = Path(work.name)
        self.folder = self.root / "tests"
        self.folder.mkdir()
        (self.folder / "test_parent.py").write_text(
            "from unittest import TestCase as Case\nclass Base(Case): pass\n", encoding="utf-8"
        )
        (self.folder / "test_api.py").write_text(
            "import unittest as ut\n"
            "from test_parent import Base as Parent\n"
            "raise RuntimeError('never import this module')\n"
            "example = 'class Fiction(Parent): def test_story(self): pass'\n"
            "def test_free(): pass\n"
            "class Helper:\n"
            "    def test_value(self): pass\n"
            "class Direct(ut.IsolatedAsyncioTestCase):\n"
            "    async def test_value(self):\n"
            "        def test_nested(): pass\n"
            "    def helper(self): pass\n"
            "class Indirect(Parent):\n"
            "    def test_value(self): pass\n",
            encoding="utf-8",
        )
        (self.folder / "browser_demo.py").write_text("def verify_visit(): pass\n", encoding="utf-8")
        self.model = {"tests": {
            "direct": {"runner": "unittest", "level": "unit",
                       "marker": marker("tests/test_api.py::Direct::test_value - 9:10")},
            "derived": {"runner": "unittest", "level": "integration",
                        "marker": marker("tests/test_api.py::Indirect::test_value - 13:13")},
            "visit": {"runner": "playwright", "level": "e2e",
                      "marker": marker("tests/browser_demo.py::verify_visit - 1:1")},
        }}

    def test_static_catalog_without_imports(self):
        self.assertEqual(unittest_methods(self.root), Counter([
            "tests/test_api.py::Direct::test_value", "tests/test_api.py::Indirect::test_value",
        ]))
        self.assertEqual(check_python_markers(self.model, self.root), [])
        self.assertEqual(check_test_catalog(self.model, self.root), [])

    def test_rejects_bad_test_sources(self):
        path = self.folder / "test_other.py"
        for contents in (
            "class Broken(",
            "import unittest\nclass Bad(unittest.TestCase):\n    def test_a(self): pass\n" +
            "    def test_a(self): pass\n",
        ):
            with self.subTest(contents=contents):
                path.write_text(contents, encoding="utf-8")
                with self.assertRaisesRegex(ValueError, r"test_other\.py"):
                    unittest_methods(self.root)
        path.unlink()
        path.symlink_to(self.folder / "test_api.py")
        with self.assertRaisesRegex(ValueError, r"test_other\.py"):
            unittest_methods(self.root)

    def test_missing_and_repeated_methods(self):
        tests = self.model["tests"]
        tests["derived"] = deepcopy(tests["direct"])
        errors = check_test_catalog(self.model, self.root)
        self.assertEqual(len(errors), 2)
        self.assertTrue(any("Indirect::test_value" in e and "нет привязки" in e for e in errors))
        self.assertTrue(any("Direct::test_value" in e and "повторная" in e for e in errors))

    def test_rejects_non_test_methods(self):
        for name in ("Helper::test_value - 7:7", "Direct::helper - 11:11", "test_free - 5:5"):
            with self.subTest(name=name):
                self.model["tests"]["derived"]["marker"] = marker("tests/test_api.py::" + name)
                self.assertEqual(check_python_markers(self.model, self.root), [])
                errors = "\n".join(check_test_catalog(self.model, self.root))
                self.assertIn("Indirect::test_value", errors)
                self.assertIn(name.split(" - ")[0], errors)

    def test_runner_and_level_are_independent(self):
        self.model["tests"]["visit"]["level"] = "integration"
        self.model["tests"]["direct"]["level"] = "e2e"
        self.assertEqual(check_test_catalog(self.model, self.root), [])
        for ref, key, wrong in (
            ("direct", "runner", "playwright"), ("visit", "runner", "unittest"),
            ("derived", "runner", "pytest"), ("visit", "runner", None),
            ("direct", "level", None), ("visit", "level", "playwright"),
            ("derived", "marker", None),
        ):
            with self.subTest(ref=ref, key=key, value=wrong):
                model = deepcopy(self.model)
                if wrong is None:
                    del model["tests"][ref][key]
                else:
                    model["tests"][ref][key] = wrong
                self.assertTrue(check_test_catalog(model, self.root))

    def test_browser_entrypoints(self):
        source = self.folder / "browser_demo.py"
        source.write_text(
            "def verify_visit(): pass\n"
            "async def verify_reopen(): pass\n"
            "def helper(): pass\n"
            "class Fixture:\n"
            "    def verify_nested(self): pass\n"
            "raise RuntimeError('never import this module')\n", encoding="utf-8"
        )
        prefix = "tests/browser_demo.py::"
        cases = Counter([prefix + "verify_visit", prefix + "verify_reopen"])
        self.assertEqual(browser_entrypoints(self.root), cases)
        tests = self.model["tests"]
        tests["reopen"] = dict(tests["visit"], marker=marker(prefix + "verify_reopen - 2:2"))
        self.assertEqual(check_test_catalog(self.model, self.root), [])
        tests["reopen"] = tests["visit"]
        errors = check_test_catalog(self.model, self.root)
        self.assertEqual(len(errors), 2)
        self.assertTrue(any("verify_reopen" in e and "нет привязки" in e for e in errors))
        self.assertTrue(any("verify_visit" in e and "повторная" in e for e in errors))
        tests["reopen"] = dict(tests["visit"], marker=marker(prefix + "helper - 3:3"))
        self.assertEqual(check_python_markers(self.model, self.root), [])
        self.assertTrue(any("helper" in e for e in check_test_catalog(self.model, self.root)))

        other = self.folder / "browser_other.py"
        for definitions in ("def verify_once(): pass\n" * 2, "def setup(): pass\n"):
            other.write_text(definitions, encoding="utf-8")
            with self.assertRaisesRegex(ValueError, r"browser_other\.py"):
                browser_entrypoints(self.root)
        (self.folder / "browser_alias.py").symlink_to(source.name)
        with self.assertRaisesRegex(ValueError, r"browser_alias\.py"):
            browser_entrypoints(self.root)
