"""Functional smoke checks. Only the dedicated CI job times the full synthetic set."""

import unittest

from tools.benchmarks.catalog import LIMITS, benchmark, check_limits


class CatalogBenchmarkTests(unittest.TestCase):
    def test_small_catalog(self):
        # A small run uses the production indexer and checks pages, ACLs and
        # visibility of dependencies before and after the new Git revision.
        report = benchmark(count=3, samples=2)
        self.assertIs(report["synthetic"], True)
        self.assertEqual(report["projects"], 3)
        self.assertNotEqual(report["old_revision"], report["new_revision"])
        self.assertEqual(set(report["metrics"]), set(LIMITS))
        for case in ("exact", "group", "miss", "list"):
            self.assertEqual(len(report["timings"][case]["samples_ms"]), 2)
        self.assertEqual(report["timings"]["unchanged"]["n"], 3)

    def test_budgets(self):
        self.assertEqual(check_limits(LIMITS), [])
        for key, limit in LIMITS.items():
            with self.subTest(metric=key):
                self.assertEqual(check_limits(LIMITS | {key: limit + 1}), [key])
                self.assertEqual(check_limits(LIMITS | {key: float("nan")}), [key])
                self.assertEqual(check_limits({k: v for k, v in LIMITS.items() if k != key}), [key])
