"""Architecture and independent layers share the existing scenario and permission model."""

import ast
import shutil
import unittest
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory

from tools.atlas import AtlasError, load
from tools.links import check_links
from tools.service import compare, redact, sources


SHOP = Path(__file__).resolve().parents[1] / "examples/storefront"


class ArchitectureTests(unittest.TestCase):
    def test_storefront_trace(self):
        model = load(SHOP)
        self.assertEqual(len(model["components"]), 8)
        self.assertEqual(model["components"]["Basket"]["parent"], "Market")
        self.assertEqual(model["connections"]["save"]["to"], "Basket")
        self.assertEqual(model["requirements"]["add_item"]["group"], ["Покупка", "Корзина"])
        self.assertEqual(model["modules"]["Cart"]["transitions"]["add"]["path"], ["visit", "submit", "save"])
        self.assertEqual(model["implements"]["Cart.add"]["calls"]["save"], "INSERT")
        self.assertEqual(model["artifacts"]["Store"]["files"], ["frontend/goods.ts", "frontend/market.css"])
        test = model["tests"]["add_to_korzina"]
        self.assertEqual(test["scenario"], "shopping")
        self.assertEqual(test["covers"], ["item", "quantity"])
        self.assertEqual(check_links({"implements": {}, "tests": model["tests"]}, SHOP), [])
        marker = test["marker"]
        tree = ast.parse((SHOP / marker["path"]).read_text(encoding="utf-8"))
        func = next(f for f in tree.body if getattr(f, "name", "") == "test_add_to_korzina")
        self.assertEqual((func.lineno, func.end_lineno), (marker["start"], marker["end"]))

    def test_layer_boundaries_and_history(self):
        model = load(SHOP)
        public = redact(model, {"code": "none", "tests": "none"})
        self.assertTrue(public["connections"])
        for key in ("tests", "artifacts", "implements"):
            self.assertFalse(public[key])
        self.assertEqual(
            sources({"tests": "tests", "code": "frontend,backend"}, model),
            {"tests:add_to_korzina": "tests/test_add_to_korzina.py"},
        )
        changed = deepcopy(model)
        changed["artifacts"]["Catalog"]["technology"] = "Kotlin"
        changed["components"]["Catalog"]["title"] = "Каталог"
        changed["connections"]["loadGoods"]["title"] = "GET"
        self.assertEqual(
            {row["kind"] for row in compare(model, changed)}, {"artifacts", "components", "connections"}
        )
        assignments = {p.name: "analysis" for p in SHOP.glob("*.atlas")}
        assignments["tests.atlas"] = "tests"
        with self.assertRaisesRegex(AtlasError, "artifact.*analysis"):
            load(SHOP, assignments=assignments)
        assignments["implementation.atlas"] = "code"
        self.assertEqual(load(SHOP, assignments=assignments), model)
        with TemporaryDirectory() as work:
            path = Path(work) / "bad.atlas"
            path.write_text('atlas "0.1" component Web "Веб" { kind system }', encoding="utf-8")
            with self.assertRaisesRegex(AtlasError, "component.*code"):
                load(work, assignments={path.name: "code"})

    def test_invalid_architecture(self):
        for file, old, new, error in (
            ("architecture", "kind system", "kind system parent Store", "parent"),
            ("architecture", "parent Market", "parent Backend", "parent"),
            ("architecture", "parent Market", "", "table"),
            ("architecture", "to Goods", "to Missing", "Missing"),
            ("shopping", "visit, loadGoods", "visit, save", "разрыв path"),
            ("shopping", "visit, submit", "visit, absent", "absent"),
            ("implementation", "at Catalog", "at Basket", "отсутствует в path"),
            ("implementation", "call submit", "call readGoods", "отсутствует в path"),
            ("implementation", "artifact Store", "artifact Unknown", "Unknown"),
            ("implementation", "frontend/goods.ts", "../private", "file"),
            ("implementation", "frontend/goods.ts", "frontend/market.css", "file"),
            ("tests", " / Корзина", " / / Корзина", "group"),
        ):
            with self.subTest(new=new), TemporaryDirectory() as work:
                shutil.copytree(SHOP, work, dirs_exist_ok=True)
                path = Path(work) / (file + ".atlas")
                text = path.read_text(encoding="utf-8")
                self.assertIn(old, text)
                path.write_text(text.replace(old, new, 1), encoding="utf-8")
                with self.assertRaisesRegex(AtlasError, error):
                    load(work)

    def test_new_words_remain_legal_identifiers(self):
        with TemporaryDirectory() as work:
            path = Path(work) / "legacy.atlas"
            path.write_text(
                'atlas "0.1" product component "P" input group "G" '
                'module connection "C" { initial at "A" final call "B" '
                "transition path at -> call on group }",
                encoding="utf-8",
            )
            self.assertEqual(load(work)["components"], {})
