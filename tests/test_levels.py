"""Уровень проверки в Atlas DSL и его видимость в истории проекта."""

import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from tools.atlas import AtlasError, load
from tools.service import compare, redact


DOMAIN = '''atlas "0.1"
product Shop "Магазин"
input unit "Обновить"
module integration "Корзина" {
  initial Open "Открыта"
  transition refresh Open -> Open on unit
}
scenario e2e "Проверка суммы" {
  priority normal given "В корзине есть товары"
  use cart:integration step refresh:cart.refresh
  expect level "Сумма обновлена"
}
scenario other "Проверка количества" {
  priority normal given "В корзине нет товаров"
  use cart:integration step refresh:cart.refresh
  expect count "Количество равно нулю"
}
'''
MARKER = "tests/test_cart.py::CartTests::test_refresh - 4:7"
TARGET = f'target "{MARKER}" covers level'


class LevelTests(unittest.TestCase):
    def setUp(self):
        project = TemporaryDirectory()
        self.addCleanup(project.cleanup)
        self.path = Path(project.name) / "shop.atlas"

    def model(self, fields):
        self.path.write_text(DOMAIN + "test refresh for e2e { " + fields + " }\n", encoding="utf-8")
        return load(self.path)

    def test_explicit_levels_preserve_bindings(self):
        for runner in ("", 'runner "unittest" '):
            fields = TARGET + ' group "Сервисы / Корзина" annotation "Пересчёт"'
            original = self.model(runner + fields)["tests"]["refresh"]
            for level in ("unit", "integration", "e2e"):
                with self.subTest(runner=runner, level=level):
                    binding = self.model(f"{runner}level {level} {fields}")["tests"]["refresh"]
                    self.assertEqual(binding, original | {"level": level})
                    self.assertEqual(binding["marker"]["symbol"], "CartTests::test_refresh")
                    self.assertEqual(binding["covers"], ["level"])
                    self.assertEqual(binding["group"], ["Сервисы", "Корзина"])
                    self.assertEqual(binding["annotation"], "Пересчёт")
                    self.assertEqual(binding["runner"], "unittest" if runner else None)

    def test_legacy_tests_and_contextual_ids(self):
        legacy = self.model('runner "pytest" target "test_cart.py::test_refresh" covers level')
        self.assertEqual(legacy["tests"]["refresh"], {
            "id": "refresh", "scenario": "e2e", "runner": "pytest",
            "target": "test_cart.py::test_refresh", "covers": ["level"],
        })
        model = self.model(TARGET)
        self.assertNotIn("level", model["tests"]["refresh"])
        self.assertEqual(model["scenarios"]["e2e"]["use"]["cart"], "integration")
        self.assertEqual(model["modules"]["integration"]["transitions"]["refresh"]["on"], "unit")
        self.assertIn("level", model["scenarios"]["e2e"]["expects"])

    def test_invalid_or_misplaced_level(self):
        for fields in (
            "level api " + TARGET, "level UNIT " + TARGET, 'level "unit" ' + TARGET,
            "level " + TARGET, "level unit level unit " + TARGET,
            'level unit runner "unittest" ' + TARGET, TARGET + " level unit",
            f'target "{MARKER}" level unit covers level',
        ):
            with self.subTest(fields=fields), self.assertRaisesRegex(
                AtlasError, rf"shop\.atlas:{len(DOMAIN.splitlines()) + 1}: ожидалось"
            ):
                self.model(fields)

    def test_level_does_not_relax_validation(self):
        for fields in (
            "level integration covers level",
            'level unit target "test_cart.py::test_refresh" covers level',
            "level unit " + TARGET.replace("4:7", "7:4"),
            'runner "unittest" level integration ' + TARGET.replace("4:7", "7:4"),
            "level e2e " + TARGET.replace("covers level", "covers count"),
        ):
            with self.subTest(fields=fields), self.assertRaises(AtlasError):
                self.model(fields)

    def test_level_diff_respects_test_access(self):
        before = self.model("level unit " + TARGET)
        after = self.model("level integration " + TARGET)
        reader = {"code": "none", "tests": "read"}
        changes = compare(redact(before, reader), redact(after, reader))
        self.assertEqual(changes, [{
            "kind": "tests", "id": "refresh", "op": "changed",
            "before": before["tests"]["refresh"], "after": after["tests"]["refresh"],
        }])
        self.assertEqual(changes[0]["before"]["level"], "unit")
        self.assertEqual(changes[0]["after"]["level"], "integration")
        guest = {"code": "none", "tests": "none"}
        self.assertEqual(redact(after, guest)["tests"], {})
        self.assertEqual(compare(redact(before, guest), redact(after, guest)), [])
