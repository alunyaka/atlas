"""Real scanner boundaries. Temporary repositories contain only text fixtures."""
import json
import tempfile
import unittest
from pathlib import Path

from tools.lens import schemas
from tools.lens.core import scan


class SchemaTests(unittest.TestCase):
    def inventory(self, files):
        with tempfile.TemporaryDirectory() as folder:
            for path, text in files.items():
                dest = Path(folder, path)
                dest.parent.mkdir(exist_ok=True, parents=True)
                dest.write_text(text, encoding="utf-8")
            return scan(folder, worktree=True, cache=False)

    def test_history(self):
        files = {"db/001.sql": """-- base
          CREATE TABLE "basket" (id INTEGER, sku TEXT, old BLOB, PRIMARY KEY(id));
          CREATE UNIQUE INDEX by_sku ON basket(sku);
          CREATE TABLE legacy(a TEXT);
        """}
        first = self.inventory(files)
        files["db/002-rename.sql"] = """
            ALTER TABLE basket RENAME TO cart;
            ALTER TABLE cart RENAME COLUMN sku TO product;
            ALTER TABLE cart ADD COLUMN units INTEGER DEFAULT 1;
            ALTER TABLE cart DROP COLUMN old;
        """
        intermediate = self.inventory(files)
        self.assertEqual(next(n["columns"] for n in intermediate["nodes"] if n["kind"] == "index"), ["product"])
        files["db/003-clean.sql"] = """
            DROP TABLE legacy;
            DROP INDEX by_sku;
            CREATE UNIQUE INDEX by_product ON cart(product DESC);
        """
        final = self.inventory(dict(reversed(files.items())))
        self.assertFalse(final["partial"], final["issues"])
        self.assertEqual([n["version"] for n in final["nodes"] if n["kind"] == "migration"], ["001", "002", "003"])
        before = {n["name"]: n["id"] for n in first["nodes"]}
        after = {n["name"]: n for n in final["nodes"]}
        self.assertEqual(after["cart"]["id"], before["basket"])
        self.assertEqual(after["product"]["id"], before["sku"])
        self.assertEqual(after["cart"]["columns"], ["id", "product", "units"])
        self.assertEqual([r["name"] for r in after["cart"]["history"]], ["basket", "cart"])
        self.assertEqual(after["product"]["line"], 3)
        self.assertEqual(after["by_product"]["columns"], ["product"])
        self.assertTrue(after["by_product"]["unique"])
        self.assertTrue({"old", "legacy", "by_sku"}.isdisjoint(after))
        self.assertIn("renames", {edge["kind"] for edge in final["edges"]})

    def test_incomplete(self):
        create = "CREATE TABLE cart (item TEXT)"
        for files in ({"002.sql": create},
                      {"001.sql": create, "003.sql": "ALTER TABLE cart RENAME TO guessed"},
                      {"V1__base.sql": create, "001.sql": create},
                      {"001.sql": "CREATE TABLE IF NOT EXISTS cart (item TEXT)"},
                      {"001.sql": "-- dialect: postgres\n" + create}):
            with self.subTest(names=list(files)):
                snapshot = self.inventory(files)
                self.assertTrue(snapshot["partial"])
                self.assertNotIn("guessed", [n["name"] for n in snapshot["nodes"]])
                self.assertFalse(any(n.get("status") == "declared" for n in snapshot["nodes"] if n["kind"] == "table"))
                self.assertTrue(any(n.get("status") == "unknown" for n in snapshot["nodes"]))

    def test_queries(self):
        snapshot = self.inventory({
            "schema.sql": "CREATE TABLE cart(id INTEGER); CREATE TABLE goods(id INTEGER, sku TEXT);",
            "db.py": '''
def checkout(db, table):
    sql = """SELECT c.id FROM cart AS c JOIN [goods] g ON g.id=c.id
             WHERE g.sku='secret; INSERT INTO phantom' /* FROM phantom */"""
    db.execute(sql)
    db.execute("UPDATE main.cart SET id = ?", [1])
    db.execute("INSERT INTO goods (sku) VALUES ('secret')")
    db.execute(f"DELETE FROM {table}")
'''})
        edges = [e for e in snapshot["edges"] if e["kind"] in ("writes", "reads")]
        self.assertEqual({(e["target"].split("::")[-1], e["kind"]) for e in edges},
                         {("cart", "reads"), ("goods", "reads"), ("cart", "writes"), ("goods", "writes")})
        self.assertTrue(all(e["source"] == "py:db.py::checkout" and e["certainty"] == "candidate" for e in edges))
        self.assertTrue(any("Динамический SQL" in i["reason"] for i in snapshot["issues"]))
        self.assertNotIn("secret", json.dumps(snapshot))
        self.assertNotIn("phantom", json.dumps(snapshot))

    def test_mapping(self):
        files = {
            "a/001.sql": "CREATE TABLE cart(id INTEGER); CREATE TABLE goods(id INTEGER);",
            "models.py": '''
class Cart:
    __tablename__ = "cart"
class Product:
    class Meta:
        db_table = "goods"
''',
            "repo.py": '''
from models import Product, Cart as Order
def assign(session):
    session.add(Order())
    session.query(Order).filter_by(id=1)
    Product.objects.get(id=1)
    Product.objects.filter(id=1).update(id=2)
'''}
        first = self.inventory(files)
        links = {(e["source"], e["kind"], e["target"].split("::")[-1]) for e in first["edges"]
                 if e.get("evidence") == "orm"}
        self.assertTrue({("py:models.py::Cart", "maps", "cart"),
                         ("py:models.py::Product", "maps", "goods")}.issubset(links))
        for key in ("cart", "goods"):
            for kind in ("reads", "writes"):
                self.assertIn(("py:repo.py::assign", kind, key), links)
        files["b/001.sql"] = "CREATE TABLE cart(id INTEGER)"
        second = self.inventory(files)
        self.assertTrue(second["partial"])
        self.assertFalse(any(e["target"].endswith("::cart") and e.get("evidence") == "orm" for e in second["edges"]))

    def test_contracts(self):
        files = {
            "routes.py": """@app.get('/goods')
def goods(): return 42
""",
            "openapi.yaml": """openapi: 3.0.3
info:
  title: shop
  version: 1.0.0
paths:
  /goods:
    get:
      responses:
        '200':
          description: ok
          content:
            application/json:
              schema:
                $ref: '#/components/schemas/Goods'
components:
  schemas:
    Goods:
      type: object
      properties:
        sku:
          type: string
""",
            "v2.openapi.json": json.dumps({"openapi": "3.1.0", "info": {"version": "2.0"},
                                          "paths": {"/goods": {"post": {"responses": {}}}}}),
        }
        first = self.inventory(files)
        self.assertFalse(first["partial"], first["issues"])
        ops = {n["name"]: n for n in first["nodes"] if n["kind"] == "contract"}
        self.assertEqual(ops["GET /goods"]["version"], "1.0.0")
        self.assertEqual(ops["GET /goods"]["line"], 7)
        self.assertEqual(ops["POST /goods"]["version"], "2.0")
        implements = [e for e in first["edges"] if e["kind"] == "implements"]
        self.assertEqual(len(implements), 1)
        self.assertEqual(implements[0]["certainty"], "candidate")
        self.assertEqual(implements[0]["target"], ops["GET /goods"]["id"])
        files["openapi.yaml"] = files["openapi.yaml"].replace("type: string", "type: integer")
        updated = self.inventory(files)
        op = next(n for n in updated["nodes"] if n["id"] == ops["GET /goods"]["id"])
        self.assertNotEqual(op["digest"], ops["GET /goods"]["digest"])

    def test_messages(self):
        files = {
            "events.proto": '''syntax = "proto3";
package shop.v1;
// message Absent {}
message CartChanged { int64 order = 1; }
''',
            "api.proto": '''syntax = "proto3";
package shop.v1;
import "events.proto";
message CartReply { bool ok = 1; }
service Carts {
  rpc Update (CartChanged) returns (CartReply);
}'''}
        first = self.inventory(files)
        self.assertFalse(first["partial"], first["issues"])
        event = next(n for n in first["nodes"] if n.get("event") == "shop.v1.CartChanged")
        self.assertEqual((event["version"], event["contractType"]), ("v1", "message"))
        self.assertNotIn("Absent", json.dumps(first))
        rpc = next(n for n in first["nodes"] if n.get("contractType") == "rpc")
        self.assertEqual(rpc["name"], "shop.v1.Carts/Update")
        self.assertEqual({e["role"] for e in first["edges"] if e["source"] == rpc["id"]}, {"request", "response"})
        self.assertTrue(any(e["source"] == rpc["id"] and e["target"] == event["id"] for e in first["edges"]))
        self.assertFalse(any(e["kind"] == "consumes" for e in first["edges"]))
        files["events.proto"] = files["events.proto"].replace("int64", "string")
        updated = self.inventory(files)
        changed = next(n for n in updated["nodes"] if n["id"] == event["id"])
        self.assertNotEqual(changed["digest"], event["digest"])

    def test_technologies(self):
        pom = """<project><dependencies><dependency>
        <groupId>com.zaxxer</groupId><artifactId>HikariCP</artifactId>
        <version>5.1.0</version></dependency></dependencies></project>"""
        files = {
            "other/pom.xml": pom,
            "cart/pom.xml": pom,
            "cart/src/Pool.scala": '''import com.zaxxer.hikari.HikariConfig
object Pool {
  def config(): HikariConfig = {
    val cfg = new HikariConfig()
    cfg.setJdbcUrl("jdbc:mysql://user:secret@customer.internal/cart")
    cfg
  }
}''',
            "cart/src/Session.java": '''public class Session {
                // cfg.setJdbcUrl("jdbc:postgresql://example");
                public void close() { conn.close(); }
            }''',
            "web/package.json": '{"name":"site", "dependencies":{"@team/web":"2.1.0"}}',
            "web/view.ts": '''import { ui } from "@team/web/src";
export function load() { return ui(); }''',
        }
        snapshot = self.inventory(files)
        names = {n["id"]: n for n in snapshot["nodes"]}
        self.assertEqual(names["file:cart/src/Pool.scala"]["language"], "scala")
        self.assertEqual(names["file:cart/src/Session.java"]["language"], "java")
        self.assertEqual(names["file:web/view.ts"]["language"], "typescript")
        self.assertIn("scala:cart/src/Pool.scala::Pool::config", names)
        self.assertIn("java:cart/src/Session.java::Session::close", names)
        self.assertIn("typescript:web/view.ts::load", names)
        imports = {e["source"]: names[e["target"]] for e in snapshot["edges"] if e["kind"] == "imports"}
        self.assertEqual(imports["file:cart/src/Pool.scala"]["path"], "cart/pom.xml")
        self.assertEqual(imports["file:web/view.ts"]["name"], "@team/web")
        tech = [n for n in names.values() if n["kind"] == "technology"]
        self.assertEqual([n["name"] for n in tech], ["mysql"])
        self.assertTrue(any(e["kind"] == "uses" and e["target"] == tech[0]["id"] for e in snapshot["edges"]))
        self.assertNotIn("secret", json.dumps(snapshot))
        self.assertNotIn("customer.internal", json.dumps(snapshot))

    def test_invalid_input(self):
        with tempfile.TemporaryDirectory() as target:
            marker = Path(target, "must-not-exist")
            files = {
                "unsafe/001.sql": f"ATTACH DATABASE '{marker}' AS unsafe;",
                "bad/001.sql": "CREATE TABLE missing (x INT, ",
                "ok/001.sql": "CREATE TABLE healthy(x INT)",
                "bad.proto": "message Incomplete {",
                "openapi.json": '{"openapi":"3.0.3","paths":',
                "broken.scala": 'object Broken {',
                "unsafe.py": f'open({str(marker)!r}, "w").close()',
            }
            snapshot = self.inventory(files)
            self.assertFalse(marker.exists())
        self.assertTrue(snapshot["partial"])
        self.assertTrue(set(files) - {"ok/001.sql", "unsafe.py"} <= {i["path"] for i in snapshot["issues"]})
        self.assertEqual([n["name"] for n in snapshot["nodes"] if n["kind"] == "table"], ["healthy"])
        self.assertFalse(schemas.accepts("photo.jpg"))
