"""Статическая проверка привязок Atlas, включая функции браузерных тестов."""

import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from tools.links import check_links, check_python_markers, marker


class JavaScriptLinkTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.source = self.root / "code-filter.js"

    def check(self, *handlers):
        implementations = {name: {"handler": name, "source": self.source.name} for name in handlers}
        return check_links({"implements": implementations, "tests": {}}, self.root)

    def test_only_top_level_declarations_resolve(self):
        self.source.write_text(
            r"""
            throw new Error("never execute the module")
            // function commented() {}
            /* export function blocked() {} */
            const text = "function quoted() {}"
            const html = `line
            function template() {}
            ${`nested ${() => { function inside() {} }}`}`
            const pattern = /[}]/g
            const value =
              function expression() {}
            function local() { function nested() {} }
            export function visible() {}
            export default async function fetchItems({ query }) { return query }
            """,
            encoding="utf-8",
        )
        self.assertEqual(self.check("local", "visible", "fetchItems"), [])
        for name in ("commented", "blocked", "quoted", "template", "inside", "expression", "nested", "missing"):
            with self.subTest(name=name):
                self.assertIn(name, self.check(name)[0])

    def test_real_modules(self):
        root = Path(__file__).resolve().parents[1]
        handlers = {
            "i18n.js": "readLanguage",
            "code-filter.js": "mountCodeFilter",
            "comparison.js": "mountComparison",
            "annotations.js": "toggleAnnotation",
            "editor.js": "mountEditor",
        }
        implementations = {
            name: {"source": "web/" + file, "handler": name} for file, name in handlers.items()
        }
        self.assertEqual(check_links({"implements": implementations, "tests": {}}, root), [])

    def test_source_boundary(self):
        target = self.root / "module.js"
        target.write_text("export function valid() {}", encoding="utf-8")
        self.assertTrue(self.check("valid"))
        self.source.symlink_to(target)
        self.assertIn("символьная ссылка", self.check("valid")[0])
        self.source.unlink()
        self.source.write_text("export function valid() {", encoding="utf-8")
        self.assertTrue(self.check("valid"))

    def test_strict_python_markers_are_opt_in(self):
        folder = self.root / "tests"
        folder.mkdir()
        (folder / "test_ui.py").write_text(
            "raise RuntimeError()\n"
            "async def standalone():\n"
            "    def nested(): pass\n"
            "class UI:\n"
            "    def click(self): pass\n",
            encoding="utf-8",
        )
        tests = {}
        model = {"implements": {}, "tests": tests}
        for ref, target in (("a", "standalone - 2:3"), ("b", "UI::click - 5:5")):
            tests[ref] = {"marker": marker("tests/test_ui.py::" + target)}
        self.assertEqual(check_python_markers(model, self.root), [])
        for target in ("standalone - 2:2", "nested - 3:3", "UI::click - 5:5", "UI::missing - 5:5"):
            with self.subTest(target=target):
                tests["c"] = {"marker": marker("tests/test_ui.py::" + target)}
                self.assertEqual(check_links(model, self.root), [])
                self.assertEqual(len(check_python_markers(model, self.root)), 1)

    def test_async_and_multiline_declarations(self):
        self.source.write_text(
            "async function load() { return 12 / 3 }\n"
            "export /* public */ async function loadMore(\n"
            "    { option = () => 1 }\n"
            ")\n"
            "{ return /[)]/.test(option) }\n"
            "const arrow = () => 1\n"
            "class Client { method() {} }\n",
            encoding="utf-8",
        )
        self.assertEqual(self.check("load", "loadMore"), [])
        self.assertEqual(len(self.check("arrow", "method", "Client.method")), 3)
        pytest = {"runner": "pytest", "target": "code-filter.js::load"}
        self.assertTrue(check_links({"implements": {}, "tests": {"a": pytest}}, self.root))

    def test_strict_checks_refuse_ambiguous_python_definitions(self):
        folder = self.root / "tests"
        folder.mkdir()
        (folder / "test_ui.py").write_text("def run(): pass\ndef run(): pass\n", encoding="utf-8")
        binding = {"marker": marker("tests/test_ui.py::run - 1:1")}
        errors = check_python_markers({"tests": {"a": binding, "b": {}}}, self.root)
        self.assertEqual(len(errors), 2)
