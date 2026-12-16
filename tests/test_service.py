"""Полный цикл Atlas через Project, локальный сервер Git, отдельный агент и SQLite."""

import json
import os
import subprocess
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from tools.admin import Store, permissions
from tools.repo import Conflict, MANIFEST
from tools.service import Problem, Project


DOMAIN = '''atlas "0.1"
product Shop "Магазин"
input Pay "Оплатить"
module Order "Заказ" {
    initial Open "Открыт"
    final Paid "Оплачен"
    transition pay Open -> Paid on Pay
}
scenario purchase "Покупка" {
    priority high
    given "Заказ открыт"
    use o:Order
    step payment: o.pay
    expect charged "Оплата принята"
    expect stock "Остаток обновлён"
}
'''
CODE = '''atlas "0.1"
implement Order.pay {
    status done
    handler "cart.charge"
    source "src/cart.py"
    ticket "private-ticket"
}
'''
TESTS = '''atlas "0.1"
test payment_ok for purchase {
    runner "pytest"
    target "tests/test_cart.py::test_pay"
    covers charged
}
'''
MORE_CHECKS = TESTS.replace("covers charged", "covers charged, stock")
LAYERS = {"analysis": ["domain.atlas"], "code": ["code.atlas"], "tests": ["tests.atlas"]}


class ServiceTests(unittest.TestCase):
    def git(self, *args):
        return subprocess.check_output(
            ["git", "-c", "core.hooksPath=/dev/null", "-c", "user.name=Agent",
             "-c", "user.email=agent@example.org", *args],
            cwd=self.work, env={"PATH": os.environ["PATH"], "HOME": str(self.tmp)},
            stderr=subprocess.PIPE, text=True,
        ).strip()

    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.work = self.tmp / "agent"
        self.origin = self.tmp / "origin.git"
        self.work.mkdir()
        self.git("init", "--bare", "-q", "--initial-branch=main", str(self.origin))
        self.git("init", "-q", "--initial-branch=main")
        self.git("remote", "add", "origin", str(self.origin))
        manifest = {"format": "atlas-project/1", "product": "Shop", "layers": LAYERS}
        initial = {
            "atlas/" + MANIFEST: json.dumps(manifest),
            "atlas/domain.atlas": DOMAIN,
            "atlas/code.atlas": CODE,
            "atlas/tests.atlas": TESTS,
            "src/cart.py": "def charge(): pass\n",
            "src/private.py": "private-file",
            "tests/test_cart.py": "def test_pay(): pass\n",
        }
        for name, text in initial.items():
            path = self.work / name
            path.parent.mkdir(exist_ok=True)
            path.write_text(text, encoding="utf-8")
        self.sha = self.publish("main")
        self.store = Store(self.tmp / "data")
        self.store.register("shop", str(self.origin), "atlas", "main", code="src", tests="tests")
        with self.store.db() as db:
            self.config = db.execute("SELECT * FROM projects WHERE id='shop'").fetchone()
        self.project = Project(self.store, self.config)
        self.branch = "main"

    def publish(self, branch):
        self.git("add", ".")
        self.git("commit", "-qm", "private-message")
        self.git("push", "-q", "origin", "HEAD:refs/heads/" + branch)
        return self.git("rev-parse", "HEAD")

    def call(self, action, body=None, *, role="analyst", name=None, branch=None, **query):
        user = name or role
        actor = {"id": user, "email": user + "@example.org"}
        return self.project.execute(action, actor, permissions(role), branch or self.branch, query, body or {})

    def rejected(self, status, *args, **kwargs):
        with self.assertRaises(Problem) as failure:
            self.call(*args, **kwargs)
        self.assertEqual(failure.exception.status, status)
        return str(failure.exception)

    def create(self):
        result = self.call("create", {"revision": self.sha})
        self.assertEqual(result["revision"], self.sha)
        self.branch = result["branch"]
        self.assertTrue(self.branch.startswith("atlas/"))

    def test_agent_push_preserves_personal_draft(self):
        self.create()
        change = DOMAIN.replace("Оплата принята", "Средства списаны ровно один раз")
        draft = {"revision": self.sha, "base": {"domain.atlas": DOMAIN},
                 "changes": {"domain.atlas": change}}
        self.call("draft", draft)
        self.assertIsNone(self.call("files", name="colleague")["draft"])
        self.assertIsNone(self.call("files", role="qa")["draft"])
        self.assertEqual(self.call("head")["revision"], self.sha)
        self.project = Project(self.store, self.config)
        self.assertEqual(self.call("files")["draft"], draft)

        # Агент дополняет автотест непосредственно через Git, пока открыт редактор.
        (self.work / "atlas/tests.atlas").write_text(MORE_CHECKS, encoding="utf-8")
        incoming = self.publish(self.branch)
        with self.assertRaises(Conflict):
            self.call("commit", draft | {"message": "Изменить ожидание"})
        with self.assertRaises(Conflict):
            self.call("validate", draft)
        editor = self.call("files")
        self.assertEqual(editor["revision"], incoming)
        self.assertEqual(editor["draft"], draft)
        self.assertEqual(editor["files"], draft["base"])

        patch = draft | {"revision": incoming, "message": "Изменить ожидание"}
        preview = self.call("validate", patch)["model"]
        self.assertEqual(preview["tests"]["payment_ok"]["covers"], ["charged", "stock"])
        self.assertEqual(self.call("head")["revision"], incoming)
        published = self.call("commit", patch)["revision"]
        self.assertIsNone(self.call("files")["draft"])
        self.assertEqual(self.call("workspace")["model"], preview)
        self.assertEqual(self.call("head", branch="main")["revision"], self.sha)
        history = self.call("history")["commits"]
        self.assertEqual([entry["sha"] for entry in history], [published, incoming, self.sha])
        self.assertEqual([entry["author"] for entry in history[:2]], ["analyst", "Agent"])
        with self.store.db() as db:
            record = db.execute("SELECT * FROM audit WHERE action='commit'").fetchone()
            self.assertEqual((record["user"], record["branch"], record["revision"]),
                             ("analyst", self.branch, published))

    def test_validation_allows_broken_draft_but_blocks_publication(self):
        self.create()
        invalid = DOMAIN.replace("expect charged ", "expect charged_twice ")
        body = {"revision": self.sha, "changes": {"domain.atlas": invalid}, "message": "broken"}
        self.call("draft", body)
        self.assertEqual(self.call("files")["draft"]["changes"], body["changes"])
        for action in ("validate", "commit"):
            reason = self.rejected(422, action, body)
            self.assertIn("charged", reason)
        self.assertEqual(self.call("head")["revision"], self.sha)
        self.assertIsNotNone(self.call("files")["draft"])
        self.call("draft", {"revision": self.sha, "changes": {}})
        self.assertIsNone(self.call("files")["draft"])

    def test_two_editors_one_branch(self):
        self.rejected(403, "files", role="owner")
        self.rejected(403, "create", {"revision": self.sha}, role="viewer")
        with self.assertRaises(Conflict):
            self.call("create", {"revision": "1" * 40})
        self.create()
        for role, layer in (("developer", "code"), ("qa", "tests"), ("analyst", "analysis")):
            editor = self.call("files", role=role)
            self.assertEqual(list(editor["files"]), LAYERS[layer])
        for name in ("domain.atlas", "code.atlas", MANIFEST, "../test.py", "unknown.atlas"):
            for action in ("commit", "validate", "draft"):
                with self.subTest(name=name, action=action):
                    self.rejected(403, action, {"revision": self.sha, "changes": {name: "x"}}, role="qa")

        code = CODE.replace("private-ticket", "private-ticket-2")
        first = self.call("commit", {"revision": self.sha, "changes": {"code.atlas": code},
                                     "message": "private-change"}, role="developer")["revision"]
        second = self.call("commit", {"revision": first, "changes": {"tests.atlas": MORE_CHECKS},
                                      "message": "private-test"}, role="qa")["revision"]
        self.assertNotEqual(first, second)
        model = self.call("workspace")["model"]
        self.assertEqual(model["implements"]["Order.pay"]["ticket"], "private-ticket-2")
        self.assertEqual(model["tests"]["payment_ok"]["covers"], ["charged", "stock"])
        self.assertEqual({row["kind"] for row in self.call("diff")["changes"]}, {"implements", "tests"})
        self.assertEqual(self.call("diff", role="guest")["changes"], [])
        self.assertFalse(self.call("workspace", role="owner", revision=first)["source"]["writable"])
        self.rejected(403, "files", revision=first)
        self.rejected(404, "workspace", branch="main", revision=second)

    def test_role_reduction_filters_draft_history_and_sources(self):
        self.create()
        raw = {"code.atlas": CODE, "tests.atlas": TESTS}
        self.call("draft", {"revision": self.sha, "changes": raw, "base": raw},
                  role="owner", name="member")
        draft = self.call("files", role="qa", name="member")["draft"]
        self.assertEqual(draft["changes"], {"tests.atlas": TESTS})
        self.assertEqual(draft["base"], {"tests.atlas": TESTS})
        self.assertIn("private-message", self.call("history")["commits"][0]["subject"])
        self.assertNotIn("private-message", json.dumps(self.call("history", role="guest")))
        data = self.call("workspace", role="guest")
        self.assertTrue(data["model"]["scenarios"])
        self.assertEqual(data["model"]["tests"], {})
        self.assertEqual(data["model"]["implements"], {})
        self.assertEqual(data["source"]["sources"], {})
        self.assertNotIn("private-ticket", json.dumps(data))
        self.rejected(403, "files", role="guest")
        for ref, path in (("code:Order.pay", "src/cart.py"), ("tests:payment_ok", "tests/test_cart.py")):
            file = self.call("file", ref=ref)
            self.assertEqual(file["path"], path)
            self.assertEqual(file["text"], (self.work / path).read_text(encoding="utf-8"))
            self.rejected(403, "file", role="guest", ref=ref)
        self.rejected(403, "file", role="owner", ref="src/private.py")

    def test_agent_cannot_change_trusted_manifest(self):
        self.create()
        path = self.work / "atlas" / MANIFEST
        manifest = json.loads(path.read_text(encoding="utf-8"))
        manifest["layers"]["tests"] = ["new.atlas"]
        (self.work / "atlas/tests.atlas").rename(self.work / "atlas/new.atlas")
        path.write_text(json.dumps(manifest), encoding="utf-8")
        self.publish(self.branch)
        self.project = Project(self.store, self.config)
        self.rejected(409, "workspace")
        self.rejected(409, "files", role="qa")
        self.rejected(409, "commit", {"revision": self.sha, "changes": {"new.atlas": TESTS}}, role="qa")

    def test_errors_in_hidden_layers_are_redacted(self):
        self.create()
        malformed = TESTS.replace("covers charged", "covers private_expectation")
        (self.work / "atlas/tests.atlas").write_text(malformed, encoding="utf-8")
        self.publish(self.branch)
        self.project = Project(self.store, self.config)
        self.assertIn("private_expectation", self.rejected(422, "workspace", role="qa"))
        guest_error = self.rejected(422, "workspace", role="guest")
        self.assertNotIn("private_expectation", guest_error)
        self.assertNotIn("tests.atlas", guest_error)

    def test_run_requires_complete_trace_and_exact_revision(self):
        self.create()
        row = {"test": "payment_ok", "status": "passed", "steps": ["payment"], "checks": ["charged"]}
        report = {"revision": self.sha, "environment": "CI", "created": "2026-01-02T03:04:05Z",
                  "results": [row]}
        for broken in ({"steps": []}, {"checks": []}, {"test": "unknown"}, {"checks": ["stock"]}):
            self.rejected(422, "run", report | {"results": [row | broken]}, role="owner")
        self.call("run", report, role="owner")
        self.assertEqual(self.call("workspace")["source"]["report"], report)
        guest = self.call("workspace", role="guest")["source"]
        self.assertIsNone(guest["report"])
        self.assertEqual(guest["run"], 0)
        self.call("commit", {"revision": self.sha, "changes": {"tests.atlas": MORE_CHECKS},
                             "message": "Добавить проверку"}, role="qa")
        self.assertIsNone(self.call("workspace")["source"]["report"])
        self.assertEqual(self.call("workspace", revision=self.sha)["source"]["report"], report)


if __name__ == "__main__":
    unittest.main()
