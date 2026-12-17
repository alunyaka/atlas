"""Annotation text and external links remain on the declaration's own layer."""

import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from tools.atlas import AtlasError, load
from tools.service import compare, redact


ANALYSIS = r"""atlas "0.1"
product Shop "Магазин"
input Add "Добавить товар"
component Web "Витрина" { kind system annotation "Выбор товара" }
component Api "Сервер" { kind system link "https://docs.example.org/api" }
connection put "Добавление" { from Web to Api annotation "По клику" }
module Cart "Корзина" {
  initial Empty "Пусто"
  final Full "Товар в корзине"
  transition add Empty -> Full on Add path put
  link "http://intranet:9980/cart"
}
scenario buy "Покупка" {
  priority normal given "В наличии"
  use c:Cart step s:c.add expect item "Товар добавлен"
  group "Продажи / Витрина"
  annotation "Товар в наличии.\nКоличество — \"1\"."
}
requirement cart "Корзина" {
  priority high text "Добавить в корзину"
  transitions Cart.add scenarios buy group "Покупка"
  annotation "Текст <b>без разметки</b>"
  link "https://пример.рф/покупка?x=1&y=2#корзина"
}
"""
CODE = """atlas "0.1"
implement Cart.add {
  status done handler "add" at Api call put "POST" group "Заказы"
  annotation "Только код"
}
"""
TESTS = """atlas "0.1"
test check_cart for buy {
  target "tests/buy.py::test_cart - 1:4" covers item group "UI"
  annotation "Только тесты" link "https://qa.example.org/cart"
}
"""


class AnnotationTests(unittest.TestCase):
    def setUp(self):
        project = TemporaryDirectory()
        self.addCleanup(project.cleanup)
        self.root = Path(project.name)

    def put(self, layer, text):
        (self.root / (layer + ".atlas")).write_text(text, encoding="utf-8")

    def requirement(self, suffix):
        self.put(
            "rule",
            'atlas "0.1" product Shop "Магазин"\n'
            'requirement cart "Корзина" { priority high text "Добавить"\n' + suffix + " }",
        )
        return load(self.root)["requirements"]["cart"]

    def test_existing_objects_do_not_gain_empty_fields(self):
        rule = self.requirement("")
        self.assertNotIn("annotation", rule)
        self.assertNotIn("link", rule)
        self.put(
            "ids",
            'atlas "0.1" input annotation "A" '
            'module link "M" { initial link "X" transition annotation link -> link on annotation }',
        )
        self.assertIn("annotation", load(self.root)["modules"]["link"]["transitions"])

    def test_metadata_survives_layering_and_respects_visibility(self):
        layers = {"analysis": ANALYSIS, "code": CODE, "tests": TESTS}
        for layer, text in layers.items():
            self.put(layer, text)
        assignments = {k + ".atlas": k for k in layers}
        model = load(self.root, assignments=assignments)
        self.assertEqual(model["components"]["Web"]["annotation"], "Выбор товара")
        self.assertEqual(model["components"]["Api"]["link"], "https://docs.example.org/api")
        self.assertEqual(model["connections"]["put"]["annotation"], "По клику")
        self.assertEqual(model["modules"]["Cart"]["link"], "http://intranet:9980/cart")
        rule = model["requirements"]["cart"]
        self.assertEqual(rule["annotation"], "Текст <b>без разметки</b>")
        self.assertEqual(rule["link"], "https://пример.рф/покупка?x=1&y=2#корзина")
        self.assertEqual(rule["group"], ["Покупка"])
        self.assertEqual(model["scenarios"]["buy"]["annotation"], 'Товар в наличии.\nКоличество — "1".')
        self.assertEqual(model["implements"]["Cart.add"]["annotation"], "Только код")
        self.assertEqual(model["tests"]["check_cart"]["annotation"], "Только тесты")
        public = redact(model, {"code": "none", "tests": "none"})
        self.assertNotIn("Только", str(public))
        self.assertNotIn("qa.example.org", str(public))
        self.assertEqual(public["requirements"]["cart"], rule)
        self.put("tests", TESTS.replace("Только тесты", "Запуск в CI"))
        changes = compare(model, load(self.root, assignments=assignments))
        self.assertEqual([(r["kind"], r["id"]) for r in changes], [("tests", "check_cart")])

    def test_accepts_http_hosts_ips_and_fragments(self):
        for url in (
            "https://host",
            "HTTP://intranet:8080/a%20b#c",
            "https://localhost/?test=1&more=2",
            "https://127.0.0.1:443",
            "https://[::1]:8080/path",
            "https://xn--e1afmkfd.xn--p1ai/",
        ):
            with self.subTest(url=url):
                self.assertEqual(self.requirement("link " + json.dumps(url))["link"], url)

    def test_api_layer_validates_links_before_analysis_arrives(self):
        self.put("tests", TESTS)
        assignments = {"tests.atlas": "tests"}
        self.assertEqual(
            load(self.root, assignments=assignments)["tests"]["check_cart"]["link"],
            "https://qa.example.org/cart",
        )
        self.put("tests", TESTS.replace("https://qa.example.org/cart", "javascript:void(0)"))
        with self.assertRaisesRegex(AtlasError, r"tests\.atlas:4: link"):
            load(self.root, assignments=assignments)

    def test_invalid_urls_identify_the_field_and_line(self):
        for url in (
            "javascript:alert(1)",
            "data:text/html,test",
            "file:///etc/hosts",
            "ftp://files",
            "//host",
            "/docs",
            "https:",
            "https:/docs",
            "https:///docs",
            "https://?x",
            "http://:80",
            "https://user:password@host/x",
            "https://@host",
            "https://example.org\\@other.org",
            "https://h:65536",
            "https://h:port",
            "http://h:0",
            "http://h:",
            "https://[::1]other:8080",
            "https://[broken",
            "https://[invalid]",
            "https://-host",
            "https://host..html",
            "https://host/%z",
            "https://a%40b",
            "https://999.1.1.1",
            "http://127.1",
            "http://0x7f000001",
            " http://x",
            "https://x a",
            "https://x/\t",
            "https://x\ny",
            "https://x/\0",
            "https://\ufeffx",
            "https://x/\u202e",
            'https://x/a"><script>',
        ):
            with self.subTest(url=url), self.assertRaisesRegex(AtlasError, r"rule\.atlas:3: link"):
                self.requirement("link " + json.dumps(url))

    def test_rejects_blank_repeated_or_misplaced_fields(self):
        for clause in (
            'annotation ""',
            'annotation "  "',
            'link ""',
            'link " "',
            'annotation "A" annotation "B"',
            'link "http://a" link "http://b"',
            'link "https://a" annotation "A"',
            'annotation "A" group "B"',
        ):
            with self.subTest(clause=clause), self.assertRaisesRegex(AtlasError, r"rule\.atlas:3:"):
                self.requirement(clause)
