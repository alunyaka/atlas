"""The architecture canvas shares a layered DSL with the editor and revision comparison."""

import json
import unittest

from tools.service import Problem, compare, parse_files, redact


DOMAIN = '''atlas "0.1"
product Shop "Магазин"
component User "Покупатель" { kind actor }
component Api "Каталог" { kind service }
connection browse "Открыть товар" { from User to Api protocol "HTTPS" annotation "Витрина" }
'''
PLACEMENT = "placement Api { x 20 y 40 width 170 height 72 }"


def project(placement=PLACEMENT, domain=DOMAIN, layer="analysis"):
    # The layout is read before the component declaration, in a different file.
    layers = {"analysis": ["shop.atlas"], "code": [], "tests": []}
    layers[layer].append("layout.atlas")
    manifest = {"format": "atlas-project/1", "product": "Shop", "layers": layers}
    files = {
        "atlas.project.json": json.dumps(manifest),
        "layout.atlas": 'atlas "0.1"\n' + placement,
        "shop.atlas": domain,
    }
    return parse_files(files)[0]


class PlacementTests(unittest.TestCase):
    def test_layout_diff(self):
        before = project()
        self.assertEqual(before["placements"]["Api"],
                         {"id": "Api", "x": 20, "y": 40, "width": 170, "height": 72})
        self.assertEqual(before["components"]["Api"], {"id": "Api", "title": "Каталог", "kind": "service"})
        moved = PLACEMENT.replace("x 20", "x 300")
        after = project(moved)
        self.assertEqual(compare(before, after), [
            {"kind": "placements", "id": "Api", "op": "changed",
             "before": before["placements"]["Api"], "after": before["placements"]["Api"] | {"x": 300}}
        ])
        renamed = project(moved, DOMAIN.replace("Каталог", "Товары"))
        self.assertEqual(renamed["placements"], after["placements"])
        self.assertEqual(renamed["components"]["Api"]["id"], "Api")
        self.assertEqual(renamed["components"]["Api"]["title"], "Товары")
        self.assertEqual([(row["kind"], row["id"]) for row in compare(after, renamed)],
                         [("components", "Api")])

    def test_placement_validation(self):
        for old, new in (
            ("x 20", "x -1"), ("x 20", "x 100001"), ("y 40", "y -1"), ("y 40", "y 100001"),
            ("width 170", "width 119"), ("width 170", "width 4097"),
            ("height 72", "height 53"), ("height 72", "height 4097"),
        ):
            with self.subTest(new=new), self.assertRaisesRegex(Problem, r"layout\.atlas:2:") as exc:
                project(PLACEMENT.replace(old, new))
            self.assertEqual(exc.exception.status, 422)
        with self.assertRaisesRegex(Problem, r"shop\.atlas:6: повторное объявление \(placement\) Api"):
            project(domain=DOMAIN + PLACEMENT)
        with self.assertRaisesRegex(Problem, r"layout\.atlas:2: не найдено объявление \(component\) Missing"):
            project(PLACEMENT.replace("Api", "Missing"))

    def test_integer_syntax_and_bounds(self):
        model = project("placement Api { x 0 y 000 width 120 height 54 }\n"
                        "placement User { x 100000 y 100000 width 4096 height 4096 }")
        self.assertEqual(model["placements"]["Api"],
                         {"id": "Api", "x": 0, "y": 0, "width": 120, "height": 54})
        self.assertEqual(model["placements"]["User"],
                         {"id": "User", "x": 100000, "y": 100000, "width": 4096, "height": 4096})
        for value in ("x 20", "y 40 x 20", "x 20 x 40", "x 20y 40", "x 0.5 y 40", 'x "20" y 40',
                      "x 2e1 y 40", "x +20 y 40", "x " + "9" * 5000 + " y 40"):
            with self.subTest(value=value[:40]), self.assertRaisesRegex(Problem, r"layout\.atlas:2:"):
                project(PLACEMENT.replace("x 20 y 40", value))

    def test_analysis_only(self):
        for layer in ("code", "tests"):
            with self.subTest(layer=layer), self.assertRaisesRegex(Problem, f"placement.*слое {layer}"):
                project(layer=layer)
            with self.assertRaisesRegex(Problem, f"placement.*слое {layer}"):
                parse_files({"layout.atlas": 'atlas "0.1"\n' + PLACEMENT}, unassigned=True,
                            assignments={"layout.atlas": layer})
        model = project()
        guest = redact(model, {"code": "none", "tests": "none"})
        self.assertEqual(guest["placements"], model["placements"])
        self.assertEqual(guest["connections"]["browse"]["protocol"], "HTTPS")

    def test_legacy_snapshot_and_contextual_names(self):
        model = project("", '''atlas "0.1"
product Shop "Магазин"
component placement "Покупатель" { kind actor }
component protocol "Сервис" { kind service }
connection width "Открыть товар" { from placement to protocol }
module height "Модуль" { initial x "Открыт" final y "Закрыт" }
''')
        self.assertEqual(model["placements"], {})
        self.assertNotIn("protocol", model["connections"]["width"])
        old = project("")
        del old["placements"]
        self.assertEqual(compare(old, project("")), [])
        for before, after, op in ((old, project(), "added"), (project(), old, "removed")):
            self.assertEqual([(r["kind"], r["id"], r["op"]) for r in compare(before, after)],
                             [("placements", "Api", op)])

    def test_protocol_is_optional_and_precedes_metadata(self):
        before = project(domain=DOMAIN.replace('protocol "HTTPS" ', ""))
        self.assertNotIn("protocol", before["connections"]["browse"])
        updated = project()
        self.assertEqual(updated["connections"]["browse"]["annotation"], "Витрина")
        self.assertEqual(updated["connections"]["browse"]["protocol"], "HTTPS")
        self.assertEqual([(r["kind"], r["id"], r["op"]) for r in compare(before, updated)],
                         [("connections", "browse", "changed")])
        for value in ('""', '"  "', 'HTTPS', '"HTTP" protocol "HTTPS"', '"HTTP" annotation "A" protocol "B"'):
            with self.subTest(value=value), self.assertRaisesRegex(Problem, r"shop\.atlas:5:"):
                project(domain=DOMAIN.replace('"HTTPS"', value))
