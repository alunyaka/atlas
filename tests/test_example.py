"""Пользовательские примеры и воспроизводимость карты."""

import re
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from tools.atlas import load
from tools.map import project, render


ROOT = Path(__file__).resolve().parents[1]
MARKET = ROOT / "examples" / "marketplace"


class ExampleTests(unittest.TestCase):
    def test_quickstart_is_a_complete_project(self):
        readme = (ROOT / "README.md").read_text(encoding="utf-8")
        source, = re.findall(r"```text\n(.*?)\n```", readme, re.DOTALL)
        with TemporaryDirectory() as folder:
            demo = Path(folder) / "demo.atlas"
            demo.write_text(source, encoding="utf-8")
            self.assertEqual(load(demo)["tests"]["cancellation"]["covers"], ["no_charge"])

    def test_map_is_current(self):
        self.assertEqual(render(load(MARKET)), (MARKET / "map.md").read_text(encoding="utf-8"))

    def test_stated_gaps_and_transition_coverage(self):
        model = load(MARKET)
        links, used = project(model)
        refs = {f"{m}.{t}" for m, mod in model["modules"].items() for t in mod["transitions"]}
        self.assertEqual(used, refs)
        self.assertEqual(links["Refund", "Order"], {"RefundSettled", "RefundRejected"})
        all_checks = {(k, e) for k, s in model["scenarios"].items() for e in s["expects"]}
        linked = {(t["scenario"], e) for t in model["tests"].values() for e in t["covers"]}
        self.assertEqual(all_checks - linked, {
            ("late_duplicate", "no_dispatch"), ("over_limit", "no_debit"),
            ("retry_refund", "same_key"), ("retry_refund", "once"),
        })

    def test_only_declared_routes_contribute_links(self):
        model = load(MARKET)
        model["scenarios"] = {"cancel_unpaid": model["scenarios"]["cancel_unpaid"]}
        links, used = project(model)
        self.assertEqual(links, {})
        self.assertEqual(used, {"Order.cancel"})
