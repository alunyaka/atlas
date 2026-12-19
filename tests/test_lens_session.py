"""One Atlas WSGI origin, two projects, real sessions, local Git and CI publications."""

import json
import os
from pathlib import Path
import secrets
from tempfile import TemporaryDirectory
from unittest.mock import patch

from test_audit_api import DESK, bearer, git, register_helpdesk
from test_company import CompanyCase
from test_lens_catalog import READER, WRITERS, descriptor, fixture, source
from tools.admin import Store, digest, permissions
from tools.company import App
from tools.lens.catalog_store import preview


API = "catalog/v1/"
SERVICES = API + "services"
PUBLISH = API + "publish"
PROJECT = "helpdesk"
PRIVATE = "private"
PROJECTS = {"orders": PROJECT, "ship": PRIVATE}
CODE = "helpdesk/intake.py"
TEST = "tests/test_flow.py"


def key(value):
    return {"HTTP_AUTHORIZATION": "Bearer " + value}


def publication(service):
    spec = {**descriptor(service), "project": PROJECTS[service]}
    return preview(fixture(service), spec)


class LensSessionCase(CompanyCase):
    def setUp(self):
        root = TemporaryDirectory(prefix="Atlas session ")
        self.addCleanup(root.cleanup)
        env = patch.dict(os.environ)
        env.start()
        self.addCleanup(env.stop)
        os.environ.pop("ATLAS_CATALOG_PUBLIC_PROJECT", None)
        self.state = Store(Path(root.name) / "data")
        self.branch = register_helpdesk(self.state)["revision"]
        self.origin = self.state.home / "helpdesk.git"
        self.main = git(self.origin, "rev-parse", "main")
        self.state.register(PRIVATE, str(self.origin), "atlas", "main", "Private desk", "helpdesk", "tests")
        self.credentials = {"name": "member", "password": secrets.token_urlsafe(20)}
        self.state.account("member", self.credentials["password"], "member@example.org")
        self.state.grant("member", PROJECT, "viewer")
        self.app = App(self.state)
        self.cookie = ""

    def registry(self):
        settings = {
            "schema": "atlas-catalog/1",
            "services": {s: {**source(s), "project": p, "owner": s + "-team"} for s, p in PROJECTS.items()},
            "groups": {"operators": {"services": ["orders", "ship"], "sources": ["orders"]}},
            "readers": {digest(READER): ["operators"]},
            "publishers": {digest(WRITERS[s]): s for s in PROJECTS},
            "aliases": {"mysql": ["maven:mysql-connector-j"]},
            "contracts": [{"consumer": "orders", "provider": "ship", "name": "dispatch",
                           "version": "v2", "confirmed": True}],
        }
        (self.state.home / "catalog.json").write_text(json.dumps(settings), encoding="utf-8")

    def publish(self, sid, status=200, **changes):
        return self.request(PUBLISH, {**publication(sid), **changes}, status=status,
                            headers={**key(WRITERS[sid]), "HTTP_COOKIE": ""})


class LensSessionTests(LensSessionCase):
    def setUp(self):
        super().setUp()
        for project in PROJECTS.values():
            self.app.index.refresh(project)

    def test_session(self):
        for action in ("lens", SERVICES):
            self.request(action, status=401, project=PROJECT)
        _, session = self.login()
        self.assertEqual([p["id"] for p in session["projects"]], [PROJECT])
        view = self.request("lens", project=PROJECT)
        self.assertEqual(view["revision"], self.main)
        self.assertEqual(view["snapshot"]["schema"], "atlas-scan/1")
        live, = self.request(SERVICES)["items"]
        self.assertEqual((live["origin"], live["project"], live["projectRevision"]), ("live", PROJECT, self.main))
        self.request("lens-index", project=PROJECT, status=404)
        self.request("catalog", status=403)
        self.authenticated("logout", {})
        for action in ("lens", SERVICES):
            self.request(action, status=401, project=PROJECT)

    def test_project(self):
        self.login()
        view = self.request("lens", **DESK, revision=self.branch, base=self.main)
        self.assertEqual((view["revision"], view["base"]), (self.branch, self.main))
        self.assertEqual((view["layers"], view["layer"]), (["code"], "code"))
        snapshot = view["snapshot"]
        for report in ("diff", "impact"):
            self.assertEqual((snapshot[report]["head"], snapshot[report]["base"]), (self.branch, self.main))
        texts = []
        for side, sha in (("base", self.main), ("head", self.branch)):
            ref = view["sources"][side][TEST]
            file = self.request("file", **DESK, revision=sha, ref=ref)
            self.assertEqual(file["path"], TEST)
            self.assertEqual(file["text"].rstrip(), git(self.origin, "show", f"{sha}:{TEST}"))
            texts.append(file["text"])
        self.assertNotEqual(*texts)
        # http.py is checked into this branch but is not an allowed source binding.
        self.assertNotIn("helpdesk/http.py", view["sources"]["head"])
        self.request("file", **DESK, ref="helpdesk/http.py", status=403)
        self.request("lens", project=PROJECT, branch="main", revision=self.branch, status=404)
        self.request("lens", project=PROJECT, branch="main", base=self.branch, status=404)
        self.request("lens", project=PRIVATE, status=403)

    def test_roles(self):
        self.login()
        refs = self.request("lens", project=PROJECT)["sources"]["head"]
        for role, layer, visible, hidden in (("read,read,none", "code", CODE, TEST),
                                             ("read,none,read", "tests", TEST, CODE)):
            with self.subTest(role=role):
                self.state.grant("member", PROJECT, role)
                self.request("lens", project=PROJECT, status=401)
                self.login()
                view = self.request("lens", project=PROJECT)
                self.assertEqual(view["layers"], [layer])
                self.assertIn(visible, view["sources"]["head"])
                self.assertNotIn(hidden, json.dumps(view))
                self.assertNotIn(hidden, json.dumps(self.request(API + "map", scope="all")))
                self.request("file", project=PROJECT, ref=refs[hidden], status=403)
                self.assertEqual(self.request("file", project=PROJECT, ref=refs[visible])["path"], visible)
                self.request("lens", project=PROJECT, layer="tests" if layer == "code" else "code", status=403)
        self.state.grant("member", PROJECT, "guest")
        self.state.admin("member")
        self.login()
        self.request("lens", project=PROJECT, status=403)
        self.request("lens", project=PRIVATE, status=403)
        directory = self.request(SERVICES, scope="all")
        self.assertEqual((directory["total"], directory["projects"]), (0, []))

    def test_catalog(self):
        self.registry()
        for service in PROJECTS:
            self.publish(service)
        self.login()

        def visible():
            rows = self.request(SERVICES, scope="all")
            self.assertEqual([p["id"] for p in rows["projects"]], [PROJECT])
            self.assertEqual({row["origin"] for row in rows["items"]}, {"live", "publication"})
            self.assertEqual({row["project"] for row in rows["items"]}, {PROJECT})
            self.assertEqual(rows["contracts"], [])
            selected, = self.request(SERVICES, language="scala", uses="mysql")["items"]
            self.assertEqual(selected["service"], "orders")
            self.assertIsNone(selected["projectRevision"])
            versions, = self.request(API + "packages", package="mysql-connector-j")["items"]
            self.assertEqual(versions["count"], 1)
            self.assertEqual(self.request(SERVICES, project=PRIVATE)["total"], 0)
            for doc in (rows, versions, self.request(API + "map", scope="all")):
                for hidden in ("ship-team", "dispatch", PRIVATE, "ship/Pool.scala"):
                    self.assertNotIn(hidden, json.dumps(doc))

        visible()
        self.state.grant("member", PRIVATE, "viewer")
        self.login()
        both = self.request(SERVICES, language="scala", uses="mysql")
        self.assertEqual({p["id"] for p in both["projects"]}, {PROJECT, PRIVATE})
        self.assertEqual(both["total"], 2)
        self.assertEqual([c["name"] for c in both["contracts"]], ["dispatch"])
        self.assertEqual(self.request(API + "packages", package="mysql-connector-j")["items"][0]["count"], 2)
        self.state.grant("member", PRIVATE, "revoke")
        self.request(SERVICES, status=401)
        self.login()
        visible()
        self.state.grant("member", PROJECT, "read,read,none")
        self.login()
        self.assertEqual(self.request(SERVICES, service="orders")["total"], 0)
        self.assertEqual(self.request(SERVICES)["items"][0]["origin"], "live")

    def test_groups(self):
        self.state.grant("member", PROJECT, "guest")
        self.login()
        password_cookie = self.cookie

        def plugin(grants):
            token = self.state.plugin_session("member", "work", "stamp", grants=grants)
            self.assertTrue(token)
            return self.app.cookie + "=" + token

        self.cookie = plugin({PROJECT: permissions("read,read,none")})
        self.assertEqual(self.request("lens", project=PROJECT)["layers"], ["code"])
        self.assertEqual(self.request(SERVICES)["total"], 1)
        self.assertEqual(self.request(SERVICES, headers={"HTTP_COOKIE": password_cookie})["total"], 0)
        store = self.app.index.store
        fetch = store.read
        updated = []

        def revoke_during_read(*args, **kwargs):
            rows = fetch(*args, **kwargs)
            self.assertTrue(rows[PROJECT]["docs"])
            updated.append(plugin({}))
            return rows

        with patch.object(store, "read", side_effect=revoke_during_read) as read:
            error = self.request(SERVICES, status=403)
            read.assert_called_once()
            self.assertNotIn(PROJECT, json.dumps(error))
        for action in ("lens", SERVICES):
            self.request(action, status=401, project=PROJECT)
        self.cookie, = updated
        self.assertEqual(self.request("session")["projects"][0]["id"], PROJECT)
        self.request("lens", project=PROJECT, status=403)
        self.assertEqual(self.request(API + "map")["nodes"], [])

    def test_publish(self):
        self.login()
        doc = publication("orders")
        self.request(SERVICES, headers=key(READER), status=503)
        self.registry()
        self.authenticated(PUBLISH, doc, status=401)
        self.request(PUBLISH, doc, headers=key(READER), status=403)
        self.request(PUBLISH, doc, headers=key(WRITERS["ship"]), status=403)
        self.request(SERVICES, headers=key(WRITERS["orders"]), status=403)
        self.request(SERVICES, headers={"HTTP_AUTHORIZATION": bearer(self.state, PROJECT)}, status=403)
        first = self.publish("orders")
        self.assertEqual(first["status"], "published")
        self.assertEqual(self.publish("orders"), {**first, "status": "unchanged"})
        self.publish("orders", status=409, build="replacement")
        self.publish("orders", status=409, sequence=doc["sequence"] - 1)
        self.assertEqual(self.request(SERVICES, service="orders")["items"][0]["build"], doc["build"])
        self.publish("ship")
        ci = self.request(SERVICES, headers=key(READER))
        self.assertEqual({row["service"] for row in ci["items"]}, {"orders", "ship"})
        self.assertNotIn("ship/Pool.scala", json.dumps(ci))
        self.assertEqual(self.request(SERVICES, service="ship")["total"], 0)

    def test_invalid(self):
        self.registry()
        self.login()
        self.request(PUBLISH, status=405)
        self.request(SERVICES, {}, status=405)
        self.request("lens", project=PROJECT, layer="unsupported", status=422)
        self.request("lens", project=PROJECT, revision="not-a-sha", status=422)
        for action, query in (("lens", "project=helpdesk&project=private"),
                              ("lens", "project=helpdesk&root=helpdesk"),
                              (SERVICES, "service=orders&service=ship"), (SERVICES, "extra=field")):
            error = self.request(action, headers={"QUERY_STRING": query}, status=400)
            self.assertNotIn("private", json.dumps(error))
        token = key(WRITERS["orders"])
        doc = publication("orders")
        duplicate = ('{"sequence":' + str(doc["sequence"]) + ',' + json.dumps(doc)[1:]).encode()
        self.request(PUBLISH, b'{"project":', status=400, headers=token)
        self.request(PUBLISH, duplicate, status=400, headers=token)
        self.request(PUBLISH, doc, status=413, headers={**token, "CONTENT_LENGTH": str(8 * 1024 * 1024 + 1)})
        self.request(PUBLISH, doc, status=415, headers={**token, "CONTENT_TYPE": "text/plain"})
        self.assertEqual(self.request(SERVICES, service="orders")["total"], 0)
