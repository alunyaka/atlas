"""One file lookup per snapshot, one GitHub permalink per matching marker."""

import unittest
from unittest.mock import Mock, patch

from tools.seed import SAMPLE_LINKS, sample_links


class SampleLinkTests(unittest.TestCase):
    def setUp(self):
        self.paths = {"tests/a.py": "a" * 40, "tests/b.py": "b" * 40}
        replace = patch.dict(SAMPLE_LINKS, {"atlas": self.paths})
        replace.start()
        self.addCleanup(replace.stop)
        self.repo = Mock()
        self.blobs = {path: digest.encode() for path, digest in self.paths.items()}
        self.repo.regular_sources.return_value = self.blobs
        self.tests = {
            "first": {"marker": {"path": "tests/a.py", "start": 3, "end": 6}},
            "second": {"marker": {"path": "tests/a.py", "start": 9, "end": 20}},
            "other": {"marker": {"path": "tests/b.py", "start": 10, "end": 12}},
            "legacy": {},
            "foreign": {"marker": {"path": "tests/not_in_demo.py", "start": 1, "end": 3}},
        }

    def test_share_blob_check_but_not_line_ranges(self):
        links = sample_links(self.repo, "1" * 40, self.tests, "atlas")
        self.repo.regular_sources.assert_called_once_with("1" * 40, set(self.paths))
        self.assertEqual(set(links), {"first", "second", "other"})
        self.assertTrue(links["first"]["url"].endswith("/tests/a.py#L3-L6"))
        self.assertTrue(links["second"]["url"].endswith("/tests/a.py#L9-L20"))

    def test_different_or_missing_blobs_have_no_public_link(self):
        self.blobs["tests/a.py"] = b"c" * 40
        self.assertEqual(set(sample_links(self.repo, "2" * 40, self.tests, "atlas")), {"other"})
        del self.blobs["tests/a.py"]
        self.assertEqual(set(sample_links(self.repo, "3" * 40, self.tests, "atlas")), {"other"})
