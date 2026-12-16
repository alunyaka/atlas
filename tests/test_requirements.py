"""Бизнес-требования, обратная совместимость и ссылки на файлы репозитория."""

import json
import subprocess
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from tools.atlas import AtlasError, check_links, load


ROOT = Path(__file__).resolve().parents[1]
DOMAIN = '''atlas "0.1"
product Shop "Магазин"
input Refresh "Обновить"
module Cart "Корзина" {
    initial Open "Открыта"
    transition refresh Open -> Open on Refresh
    transition clear Open -> Open on Refresh
}
scenario update "Обновление" {
    priority normal given "Есть товары" use c:Cart step s:c.refresh expect total "Сумма верна"
}
'''
RULES = '''atlas "0.1"
requirement update "Стоимость корзины" {
    priority critical
    text "При обновлении пересчитать сумму с учётом скидок."
    transitions Cart.refresh, Cart.clear
    scenarios update
}
'''
LINKS = '''atlas "0.1"
implement Cart.refresh {
    status done handler "shop.cart.refresh" source "shop/cart.py" ticket "C-7"
}
test check_price for update {
    runner "pytest" target "tests/test_cart.py::test_total" covers total
}
'''


class RequirementTests(unittest.TestCase):
    def setUp(self):
        project = TemporaryDirectory()
        self.addCleanup(project.cleanup)
        self.root = Path(project.name)
        self.rules = self.root / "analysis.atlas"
        self.domain = self.root / "domain.atlas"
        self.domain.write_text(DOMAIN, encoding="utf-8")

    def test_marketplace_traces_all_transitions_and_scenarios(self):
        model = load(ROOT / "examples/marketplace")
        requirements = model["requirements"].values()
        all_refs = {f"{m}.{t}" for m, mod in model["modules"].items() for t in mod["transitions"]}
        self.assertEqual({ref for r in requirements for ref in r["transitions"]}, all_refs)
        self.assertEqual({s for r in requirements for s in r["scenarios"]}, set(model["scenarios"]))
        for rule in requirements:
            routes = [model["scenarios"][key] for key in rule["scenarios"]]
            visited = {f"{s['use'][step['instance']]}.{step['transition']}"
                       for s in routes for step in s["steps"]}
            self.assertLessEqual(set(rule["transitions"]), visited, rule["id"])

    def test_links_resolve_across_files_in_separate_namespaces(self):
        self.rules.write_text(RULES, encoding="utf-8")
        model = load(self.root)
        self.assertEqual(model["requirements"]["update"], {
            "id": "update", "title": "Стоимость корзины", "priority": "critical",
            "text": "При обновлении пересчитать сумму с учётом скидок.",
            "transitions": ["Cart.refresh", "Cart.clear"], "scenarios": ["update"],
        })

    def test_optional_lists(self):
        for fields, transitions, scenarios in [
            ("", [], []), ("transitions Cart.refresh", ["Cart.refresh"], []),
            ("scenarios update", [], ["update"]),
        ]:
            with self.subTest(fields=fields):
                rule = f'requirement r "Заголовок" {{ priority high text "Правило" {fields} }}'
                self.rules.write_text('atlas "0.1"\n' + rule, encoding="utf-8")
                result = load(self.root)["requirements"]["r"]
                self.assertEqual((result["transitions"], result["scenarios"]), (transitions, scenarios))

    def test_invalid_rules_report_the_declaration_site(self):
        for old, new in [
            ("Cart.refresh", "Other.refresh"), ("Cart.refresh", "Cart.unknown"),
            ("Cart.clear", "Cart.refresh"), ("transitions Cart.refresh, Cart.clear", "transitions"),
            ("scenarios update", "scenarios unknown"), ("scenarios update", "scenarios update,update"),
            ("priority critical", "priority low"), ("text", "given"),
            ("}", '} requirement update "Дубль" { priority high text "Правило" }'),
        ]:
            with self.subTest(new=new):
                self.rules.write_text(RULES.replace(old, new), encoding="utf-8")
                with self.assertRaisesRegex(AtlasError, r"analysis\.atlas:\d+:"):
                    load(self.root)

    def test_analysis_layer(self):
        self.rules.write_text(RULES, encoding="utf-8")
        for layer in ("code", "tests"):
            layers = {"analysis": ["domain.atlas"], "code": [], "tests": []}
            layers[layer].append("analysis.atlas")
            data = {"format": "atlas-project/1", "product": "Shop", "layers": layers}
            (self.root / "atlas.project.json").write_text(json.dumps(data), encoding="utf-8")
            with self.subTest(layer=layer), self.assertRaisesRegex(AtlasError, "слое " + layer):
                load(self.root)

    def test_legacy_identifiers_and_bindings(self):
        source = (DOMAIN + 'implement Cart.refresh { status done handler "shop.cart.refresh" }')
        for old, new in [("Shop", "requirement"), ("Cart", "source"), ("Open", "text"),
                         ("refresh", "transitions"), ("update", "scenarios")]:
            source = source.replace(old, new)
        self.domain.write_text(source, encoding="utf-8")
        model = load(self.root)
        self.assertEqual(model["requirements"], {})
        self.assertIsNone(model["implements"]["source.transitions"]["source"])

    def test_source_is_checked_before_normalizing_the_path(self):
        for path in ["/tmp/cart.py", "C:/cart.py", "shop//cart.py", "shop/cart.py/",
                     "./cart.py", "shop/./cart.py", "shop/../cart.py", "shop/.env", ".git/config",
                     "shop\\cart.py", "shop/\0cart.py", "shop/cart.py\n"]:
            self.rules.write_text(LINKS.replace('"shop/cart.py"', json.dumps(path)), encoding="utf-8")
            with self.subTest(path=path), self.assertRaisesRegex(AtlasError, "source"):
                load(self.root)


class LinkTests(unittest.TestCase):
    def setUp(self):
        project = TemporaryDirectory()
        self.addCleanup(project.cleanup)
        self.root = Path(project.name)
        self.model = self.root / "atlas"
        self.model.mkdir()
        (self.model / "domain.atlas").write_text(DOMAIN, encoding="utf-8")
        self.links = self.model / "links.atlas"
        self.links.write_text(LINKS, encoding="utf-8")
        self.handler = self.root / "shop/cart.py"
        self.target = self.root / "tests/test_cart.py"
        for file in (self.handler, self.target):
            file.parent.mkdir()
        self.handler.write_text('raise RuntimeError()\nasync def refresh(): pass', encoding="utf-8")
        self.target.write_text('raise RuntimeError()\ndef test_total(): pass', encoding="utf-8")

    def test_static_only(self):
        model = load(self.model)
        self.assertEqual(model["implements"]["Cart.refresh"]["source"], "shop/cart.py")
        self.assertEqual(check_links(model, self.root), [])
        self.links.write_text(LINKS.replace('source "shop/cart.py"', ''), encoding="utf-8")
        self.assertEqual(check_links(load(self.model), self.root), [])

    def test_pytest_parameter_id_is_opaque(self):
        parameterized = LINKS.replace("::test_total", "::test_total[cart::2]")
        self.links.write_text(parameterized, encoding="utf-8")
        self.assertEqual(check_links(load(self.model), self.root), [])
        self.links.write_text(parameterized.replace("::test_total", "::test_other"), encoding="utf-8")
        self.assertEqual(len(check_links(load(self.model), self.root)), 1)

    def test_class_methods_and_nested_functions(self):
        self.handler.write_text("class Cart:\n    def refresh(self): pass", encoding="utf-8")
        self.target.write_text("class TestCart:\n    def test_total(self): pass", encoding="utf-8")
        self.assertEqual(len(check_links(load(self.model), self.root)), 2)
        methods = LINKS.replace("cart.refresh", "cart.Cart.refresh").replace(
            "::test_total", "::TestCart::test_total")
        self.links.write_text(methods, encoding="utf-8")
        self.assertEqual(check_links(load(self.model), self.root), [])
        self.handler.write_text("def outer():\n    def refresh(): pass", encoding="utf-8")
        self.links.write_text(LINKS, encoding="utf-8")
        self.assertEqual(len(check_links(load(self.model), self.root)), 2)

    def test_wrong_module_and_invalid_target(self):
        for target in ["../tests/test_cart.py::test_total", ".hidden/x.py::test_total",
                       "tests/test_cart.py", "tests/test_cart.py::test_total()",
                       "tests/test_cart.py::test_total[missing"]:
            content = LINKS.replace("shop.cart.refresh", "other.cart.refresh").replace(
                "tests/test_cart.py::test_total", target)
            self.links.write_text(content, encoding="utf-8")
            with self.subTest(target=target):
                self.assertEqual(len(check_links(load(self.model), self.root)), 2)

    def test_symlinks_in_files_and_directories(self):
        for path in [self.handler, self.target.parent]:
            real = path.rename(path.with_suffix(".original"))
            path.symlink_to(real, target_is_directory=real.is_dir())
        errors = check_links(load(self.model), self.root)
        self.assertEqual(len(errors), 2)
        for error in errors:
            self.assertIn("символьная ссылка", error)

    def test_cli_reports_all_problems_at_once(self):
        command = [sys.executable, str(ROOT / "tools/atlas.py"), str(self.model),
                   "--check-links", str(self.root)]
        subprocess.run(command, capture_output=True, check=True)
        self.handler.write_text("def invalid(", encoding="utf-8")
        self.target.rename(self.target.with_suffix(".moved"))
        result = subprocess.run(command, capture_output=True, text=True)
        self.assertEqual(result.returncode, 1)
        self.assertIn("links.atlas:2: implement Cart.refresh", result.stderr)
        self.assertIn("links.atlas:5: test check_price", result.stderr)
        self.assertNotIn("Traceback", result.stderr)
