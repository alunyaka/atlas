"""Marker syntax, portable source links and checks without a test runner."""

import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from tools.atlas import load
from tools.links import check_links, marker, permalink

ROOT = Path(__file__).resolve().parents[1]


class MarkerTests(unittest.TestCase):
    def test_examples_are_backward_compatible(self):
        support = load(ROOT / "examples/helpdesk/atlas")
        self.assertEqual(len(support["tests"]), 6)
        for test in support["tests"].values():
            self.assertIsNone(test["runner"])
            self.assertEqual(test["marker"], marker(test["target"]))
        self.assertFalse(check_links(support, ROOT / "examples/helpdesk"))
        self.assertNotIn("marker", load(ROOT / "examples/marketplace")["tests"]["late_money"])

    def test_permalinks_are_pinned_to_the_file_and_commit(self):
        loc = marker("qa/т #%.ts::Group::checkout - 9:17")
        self.assertEqual(loc["symbol"], "Group::checkout")
        url, sha = "https://repo.example/team/tests", "a" * 40
        encoded = "qa/%D1%82%20%23%25.ts"
        self.assertEqual(permalink(url, "github", sha, loc), f"{url}/blob/{sha}/{encoded}#L9-L17")
        self.assertEqual(permalink(url, "gitlab", sha, loc), f"{url}/-/blob/{sha}/{encoded}#L9-17")
        self.assertTrue(permalink(url, "github", sha, loc | {"end": 9}).endswith("#L9"))

    def test_invalid_marker(self):
        for value in (
            "../case::fn",
            "/file::fn",
            "qa/../f::fn",
            "bad\\file::fn",
            "C:/file::fn",
            "a/.git/f::fn",
            "a::",
            "a:: ",
            "a",
            " file::f",
            "a::f\n",
        ):
            with self.subTest(value=value), self.assertRaises(ValueError):
                marker(value + " - 1:9")
        for span in ("1", "2:1", "0:1", "1:-2", "1:3.5", "2:3#x", "1:3:4", "1:*", "1:"):
            with self.subTest(span=span), self.assertRaises(ValueError):
                marker("a::fn - " + span)

    def test_check_files_in_any_language_without_execution(self):
        with TemporaryDirectory() as root:
            path = Path(root, "suite.ts")
            case = {"marker": marker("suite.ts::test - 1:2")}
            model = {"implements": {}, "tests": {"binding": case}}
            self.assertTrue(check_links(model, root))
            path.write_bytes(b"throw 'must not run'\r\n// end")
            self.assertFalse(check_links(model, root))
            path.write_bytes(b"first only\n")
            self.assertTrue(check_links(model, root))
