"""Проверка необязательной разметки файлов по слоям проекта."""

import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from tools.atlas import AtlasError, load


DOMAIN = '''atlas "0.1"
product Shop "Магазин"
input Refresh "Обновить"
module Cart "Корзина" { initial Open "Открыта" transition refresh Open->Open on Refresh }
scenario check "Обновление" {
    priority normal given "Есть товары" use c:Cart step s:c.refresh expect total "Сумма верна"
}
'''


class ManifestTests(unittest.TestCase):
    def setUp(self):
        project = TemporaryDirectory()
        self.addCleanup(project.cleanup)
        self.root = Path(project.name)
        self.manifest = self.root / "atlas.project.json"
        self.domain = self.root / "shop" / "cart.atlas"
        self.domain.parent.mkdir()
        self.domain.write_text(DOMAIN, encoding="utf-8")
        self.layers = {"analysis": ["shop/cart.atlas"], "code": [], "tests": []}
        self.data = {"format": "atlas-project/1", "product": "Shop", "layers": self.layers}

    def write(self, **overrides):
        self.manifest.write_text(json.dumps(self.data | overrides), encoding="utf-8")

    def test_optional_manifest_preserves_model(self):
        expected = load(self.root)
        self.write()
        self.assertEqual(load(self.root), expected)

    def test_declarations_in_wrong_layer(self):
        for layer, text in {
            "code": 'implement Cart.refresh {status planned}',
            "tests": 'test c for check {runner "pytest" target "test.py" covers total}',
        }.items():
            (self.root / f"{layer}.atlas").write_text(f'atlas "0.1"\n{text}', encoding="utf-8")
            self.layers[layer].append(f"{layer}.atlas")
        self.write()
        load(self.root)
        for left, right in [("code", "tests"), ("analysis", "tests"), ("analysis", "code")]:
            swapped = self.layers | {left: self.layers[right], right: self.layers[left]}
            self.write(layers=swapped)
            with self.subTest(left=left, right=right), self.assertRaisesRegex(AtlasError, "слое"):
                load(self.root)

    def test_strict_schema_and_product(self):
        for changes in [{"format": "atlas-project/2"}, {"product": "Other"}, {"extra": []},
                        {"layers": {"analysis": ["shop/cart.atlas"]}},
                        {"layers": self.layers | {"code": ""}},
                        {"layers": self.layers | {"other": []}}]:
            self.write(**changes)
            with self.subTest(changes=changes), self.assertRaises(AtlasError):
                load(self.root)
        for key in ["product", "code"]:
            raw = json.dumps(self.data).replace(f'"{key}":', f'"{key}":null,"{key}":')
            self.manifest.write_text(raw, encoding="utf-8")
            with self.subTest(duplicate=key), self.assertRaisesRegex(AtlasError, "повтор"):
                load(self.root)

    def test_exact_file_list(self):
        for names in [[], ["shop/cart.atlas"] * 2, ["shop/cart.atlas", "ghost.atlas"],
                      ["./shop/cart.atlas"], ["../cart.atlas"], [str(self.domain)], [None]]:
            self.write(layers=self.layers | {"analysis": names})
            with self.subTest(names=names), self.assertRaises(AtlasError):
                load(self.root)

    def test_symlinks(self):
        self.write()
        for file in [self.manifest, self.domain]:
            real = file.rename(file.with_suffix(".source"))
            file.symlink_to(real)
            with self.subTest(file=file), self.assertRaisesRegex(AtlasError, "символьн"):
                load(self.root)
            file.unlink()
            real.rename(file)
