"""Лексика, сборка проекта и проверка ссылок Atlas DSL 0.1."""

import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from tools.atlas import AtlasError, load


DOMAIN = r'''# Объявления могут идти после ссылок на них.
atlas "0.1"
product _Shop2 "Магазин \"Книги\" #1" # ещё один комментарий
module Cart "Корзина"{
    transition refresh Open->Open on Refresh
    initial Open "Открыта"
    final Closed "Закрыта"
}
input Refresh "Обновить"
'''

BINDINGS = '''atlas "0.1"
test Cart for Cart { runner "pytest" target "test.py::test_cart" covers c,total }
implement Cart.refresh { status done handler "shop.refresh" ticket "C-7" }
scenario Cart "Обновление" {
    priority normal given "Есть товары"
    use c:Cart
    step c:c.refresh
    expect c "Корзина открыта"
    expect total "Стоимость пересчитана"
}
'''


class ValidationTests(unittest.TestCase):
    def setUp(self):
        project = TemporaryDirectory()
        self.addCleanup(project.cleanup)
        self.root = Path(project.name)
        self.domain = self.root / "model" / "cart.atlas"
        self.domain.parent.mkdir()
        self.bindings = self.root / "bindings.atlas"
        self.domain.write_text(DOMAIN, encoding="utf-8")
        self.bindings.write_text(BINDINGS, encoding="utf-8")

    def test_project_and_separate_namespaces(self):
        (self.root / "notes.md").write_text("Не часть модели", encoding="utf-8")
        model = load(self.root)
        self.assertEqual(model["product"]["title"], 'Магазин "Книги" #1')
        self.assertEqual(model["implements"]["Cart.refresh"]["handler"], "shop.refresh")
        self.assertEqual(model["tests"]["Cart"]["covers"], ["c", "total"])
        self.assertEqual(model["scenarios"]["Cart"]["use"], {"c": "Cart"})
        self.assertFalse(load(self.domain)["tests"])  # Привязки необязательны.

    def test_project_constraints_across_files(self):
        for extra in ['atlas "0.2"', 'atlas "0.1" product X "Ещё один"',
                      'atlas "0.1" event Refresh "Дубль"', BINDINGS, 'input A "Без версии"']:
            with self.subTest(extra=extra), self.assertRaises(AtlasError):
                (self.root / "extra.atlas").write_text(extra, encoding="utf-8")
                load(self.root)

    def test_invalid_encoding(self):
        self.domain.write_bytes(b'atlas "0.1"\nproduct Shop "\xff"')
        with self.assertRaisesRegex(AtlasError, r"cart\.atlas:2: .*UTF-8"):
            load(self.root)

    def reject_changes(self, path, original, changes):
        for old, new in changes:
            with self.subTest(old=old, new=new):
                self.assertIn(old, original)
                path.write_text(original.replace(old, new, 1), encoding="utf-8")
                with self.assertRaisesRegex(AtlasError, r"\.atlas:\d+: .+"):
                    load(self.root)

    def test_lexicon_and_module(self):
        self.reject_changes(self.domain, DOMAIN, [
            ("_Shop2", key) for key in ["done", "critical", "1Cart", "Магазин", "a-b"]
        ] + [
            ('"Корзина"', value) for value in ['""', r'"\t "', r'"\q"', '"две\nстроки"']
        ] + [
            ("product _Shop2", "input _Shop2"), ("initial", "state"), ("final", "initial"),
            ("final Closed", "final Open"), ("Open->Open", "Closed->Open"),
            ("Open->Open", "Open->Other"), ("on Refresh", "on refresh"),
            ("on Refresh", "on Refresh transition refresh Open->Open on Refresh"),
        ])

    def test_scenario_and_bindings(self):
        self.reject_changes(self.bindings, BINDINGS, [
            ("use c:Cart", ""), ("use c:Cart", "use c:Cart use c:Cart"),
            ("step c:c.refresh", ""), ("step c:c.refresh", "step c:c.refresh step c:c.refresh"),
            ("expect total", "expect c"), ("priority normal", "priority low"),
            ("for Cart", "for Other"), ("covers c,total", "covers c,c"),
            ("covers c,total", "covers"), ("covers c,total", "covers missing"),
            ("Cart.refresh", "Cart.unknown"), ("status done", "status ready"),
            ('handler "shop.refresh"', ""),
            ('handler "shop.refresh" ticket "C-7"', 'ticket "C-7" handler "shop.refresh"'),
            ("scenario Cart", "implement Cart.refresh {status planned} scenario Cart"),
        ])

    def test_covers_is_local_to_selected_scenario(self):
        other = BINDINGS[BINDINGS.index("scenario Cart"):].replace("scenario Cart", "scenario Other")
        other = other.replace("expect total", "expect price")
        self.bindings.write_text(BINDINGS + other, encoding="utf-8")
        load(self.root)
        self.bindings.write_text(BINDINGS.replace("for Cart", "for Other") + other, encoding="utf-8")
        with self.assertRaisesRegex(AtlasError, r"bindings\.atlas:2: .*total"):
            load(self.root)

    def test_reference_error_points_to_the_use_site(self):
        self.bindings.write_text(BINDINGS.replace("c.refresh", "c.unknown"), encoding="utf-8")
        with self.assertRaisesRegex(AtlasError, r"bindings\.atlas:7: .*unknown"):
            load(self.root)
