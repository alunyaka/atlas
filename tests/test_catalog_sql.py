"""Compare SQL catalog pages with the full, permission-scoped document path."""
from contextlib import contextmanager
import json
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from test_lens_organization import project, summary
from tools.admin import Store
from tools.lens import catalog_sql, organization
from tools.lens.index_store import IndexStore


OLD = "a" * 40
NEW = "b" * 40


def projections(pid, package="db-access", revision=OLD, *, split=False, many=False):
    source = summary(package=package)
    graph = source["snapshot"]
    graph["revision"] = source["revision"] = revision
    qa = summary("tests")
    if many:
        for i in range(63, -1, -1):
            graph["nodes"].append(dict(id=f"p{i}", kind="package", path="pom.xml",
                                       name=f"lib-{i:02}", ecosystem="maven", version=None))
        for i in range(9):
            path = f"src/other-{i}.scala"
            graph["roots"].append(path)
            graph["nodes"].append(dict(id=f"src{i}", kind="file", path=path, language="scala"))
            graph["nodes"].append(dict(id=f"case{i}", kind="test", name=f"test_{i}", path="qa/check.py"))
        # The proof for a package can be outside the first five file examples.
        graph["edges"].append(dict(kind="imports", source="src8", target="p63"))
        graph["edges"].append(dict(kind="uses", source="src8", target="data", line=88))
        graph["partial"] = True
    code = organization._live(project(pid, tests="none"), source)
    tests = organization._live(project(pid, code="none"), qa)
    both = [code, tests] if split else [organization._live(project(pid), source)]
    return {"code": [code], "tests": [tests], "both": both}


class CatalogSQLTests(unittest.TestCase):
    def setUp(self):
        root = TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.state = Store(Path(root.name))
        self.index = IndexStore(self.state)
        self.projects = []

    def add(self, pid, **options):
        self.state.register(pid, f"/tmp/{pid}.git", "atlas", "main")
        self.projects.append(project(pid))
        sig = self.index.signature(pid)
        self.assertTrue(self.index.begin(pid, sig, OLD))
        self.assertTrue(self.index.finish(pid, sig, OLD, projections(pid, **options)))
        return sig

    def search(self, kind="services", *, indexed=True, **options):
        return organization.search(self.state, self.projects, self.index.read, kind, options, indexed=indexed)

    def compare(self, **filters):
        for kind in ("services", "packages", "map"):
            with self.subTest(kind=kind, filters=filters):
                full = self.search(kind, indexed=False, **filters)
                self.assertEqual(full, self.search(kind, **filters))

    def test_equivalent_search(self):
        self.add("shop", many=True)
        self.add("billing", package="Straße", split=True)
        self.add("third", package="tzdata")
        for query in (
            {}, {"scope": "all"}, {"scope": "tests"}, {"package": "strasse", "version": "2.1"},
            {"language": "scala", "profile": "DEFAULT"}, {"language": "python", "scope": "all"},
            {"language": "scala", "mode": "project", "scope": "all", "service": "@billing/tests"},
            {"service": "@shop/code"}, {"version": "unknown"}, {"package": "empty"},
            {"version": "unknown", "limit": 2, "offset": 3}, {"limit": 1, "offset": 2},
            {"evidence": "candidate"}, {"owner": "someone"}, {"environment": "prod"},
            {"evidence": "observed"}, {"project": "shop", "package": "lib-63"},
        ):
            self.compare(**query)
        # Aliases belong to the operator and may change independently of the index.
        settings = dict(schema="atlas-catalog/1", groups={}, readers={}, publishers={}, services={},
                        aliases={"mysql": ["maven:db-access", "lib-63"]})
        (self.state.home / "catalog.json").write_text(json.dumps(settings))
        self.compare(uses="MYSQL", evidence="path")
        self.compare(evidence="path", language="Scala")
        row, = self.search(package="LIB-63", uses="mysql")["items"]
        self.assertEqual(row["packages"][0]["source"]["line"], 88)
        self.assertEqual(self.search(package="strasse")["total"], 1)

    def test_scopes(self):
        self.add("shop", split=True)
        self.add("private")
        for code, tests, expected in (
            ("read", "none", ["@shop/code"]), ("none", "edit", ["@shop/tests"]),
            ("edit", "read", ["@shop/code", "@shop/tests"]), ("none", "none", []),
        ):
            self.projects = [project("shop", code, tests), project("private", "none", "none")]
            self.compare(scope="all")
            page = self.search(scope="all")
            self.assertEqual(page["index"]["total"], int(bool(expected)))
            self.assertEqual([row["service"] for row in page["items"]], expected)
            for kind in ("services", "packages", "map"):
                result = json.dumps(self.search(kind, scope="all"))
                self.assertNotIn("@private/", result)
                self.assertEqual("test-tools" in result, tests != "none")
                self.assertEqual("db-access" in result, code != "none")

    def test_rebuild(self):
        sig = self.add("shop")
        self.assertTrue(self.index.begin("shop", sig, NEW))
        self.compare(package="db-access")
        replacement = projections("shop", "replacement", NEW)
        # A partial SQL update must not make the old result disappear.
        original = catalog_sql.replace

        def interrupted(*args):
            original(*args)
            raise sqlite3.OperationalError("interrupted")

        with patch.object(catalog_sql, "replace", interrupted), self.assertRaises(sqlite3.OperationalError):
            self.index.finish("shop", sig, NEW, replacement)
        self.index.mark("shop", sig, "failed")
        self.compare(package="db-access")
        page = self.search(package="db-access")
        self.assertEqual(page["index"]["failed"], 1)
        self.assertTrue(page["items"][0]["stale"])
        self.assertEqual(page["items"][0]["revision"], OLD)
        self.assertTrue(self.index.begin("shop", sig, NEW))
        self.assertTrue(self.index.finish("shop", sig, NEW, replacement))
        self.assertEqual(self.search(package="replacement")["items"][0]["revision"], NEW)
        for kind in ("services", "packages", "map"):
            result = self.search(kind, package="db-access")
            self.assertFalse(result.get("nodes") or result.get("items"))
            self.assertEqual(result["index"]["ready"], 1)
        with self.state.db() as db:
            db.execute("UPDATE projects SET base='other' WHERE id='shop'")
        self.assertEqual(self.search()["index"]["building"], 1)
        self.assertFalse(self.search(package="replacement")["items"])

    def test_scale(self):
        for i in range(100):
            self.add(f"shop-{i}", package=f"dep-{i}")
        db_context = self.state.db

        @contextmanager
        def restricted():
            def authorize(action, table, column, *_):
                if action == sqlite3.SQLITE_READ and table == "catalog_index" and column in ("code", "tests", "both"):
                    return sqlite3.SQLITE_DENY
                return sqlite3.SQLITE_OK

            with db_context() as db:
                db.set_authorizer(authorize)
                yield db

        with patch.object(self.state, "db", restricted):
            page = self.search(package="dep-99")
            self.assertEqual(page["index"]["ready"], 100)
            self.assertEqual([row["project"] for row in page["items"]], ["shop-99"])
            self.assertFalse(page["partial"])
            self.assertEqual(self.search("packages", package="dep-99")["total"], 1)
            self.assertTrue(self.search("map", package="dep-99")["nodes"])
            self.assertEqual(self.search(offset=99)["items"][0]["project"], "shop-99")
