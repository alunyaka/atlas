"""Интеграционные тесты Git без сети. Свежий сервер и независимые кэши клиентов."""

import os
import subprocess
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from tools.repo import Conflict, MAX_FILE, Repo, RepoError


BRANCH = "atlas/оплата/42"
MODEL = "projects/shop"
DOMAIN = "rules/товары [1].atlas"


class RepoTests(unittest.TestCase):
    def git(self, *args, cwd=None):
        return subprocess.check_output(
            ["git", "-c", "core.hooksPath=/dev/null", "-c", "user.name=Ivan",
             "-c", "user.email=ivan@example.org", *args],
            cwd=cwd or self.work, env={"PATH": os.environ["PATH"], "HOME": str(self.tmp)},
            stderr=subprocess.PIPE,
        ).decode().strip()

    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.work = self.tmp / "agent"
        self.origin = self.tmp / "origin bare"
        self.model = self.work / MODEL
        (self.model / "rules").mkdir(parents=True)
        self.git("init", "--bare", "-q", "--initial-branch=main", str(self.origin))
        self.git("init", "-q", "--initial-branch=main")
        self.git("remote", "add", "origin", str(self.origin))
        (self.work / "other.atlas").write_text("outside")
        (self.work / "app.py").write_text("print(1)\n")
        (self.model / "atlas.project.json").write_text("{}")
        (self.model / DOMAIN).write_text("before\n")
        (self.model / DOMAIN).chmod(0o755)
        (self.model / "tests.atlas").write_text("tests")
        (self.model / "notes.md").write_text("other")
        self.sha = self.publish()
        self.repo = self.connect()

    def publish(self):
        self.git("add", ".")
        self.git("commit", "-qm", "Initial")
        self.git("push", "-q", "origin", "main")
        return self.git("rev-parse", "HEAD")

    def connect(self, name="cache", root=MODEL, base="main"):
        repo = Repo(self.tmp / name, str(self.origin), root, base)
        repo.refresh()
        return repo

    def commit(self, repo, changes, *, branch=BRANCH, expected=None, author="Анна"):
        return repo.commit(branch, expected or self.sha, changes, "Уточнение", author, "qa@example.org")

    def test_snapshot_and_history(self):
        self.assertEqual(self.repo.branches(), {"main": self.sha})
        self.assertEqual(self.repo.files(self.sha), {
            DOMAIN: "before\n", "tests.atlas": "tests", "atlas.project.json": "{}",
        })
        self.assertEqual(self.repo.source(self.sha, "app.py"), "print(1)\n")
        self.assertEqual(self.repo.source(self.sha, f"{MODEL}/{DOMAIN}"), "before\n")
        self.repo.create(BRANCH, self.sha)
        changes = {DOMAIN: "заказ\n", "tests.atlas": "оплата\r\n"}
        new = self.commit(self.repo, changes)
        self.assertEqual(self.repo.branches(), {"main": self.sha, BRANCH: new})
        self.assertEqual(self.git("rev-parse", BRANCH, cwd=self.origin), new)
        self.assertEqual(self.git("rev-list", "--parents", "-1", new, cwd=self.origin), f"{new} {self.sha}")
        self.assertEqual(self.git("rev-parse", "main", cwd=self.origin), self.sha)
        self.assertEqual(self.repo.files(new), changes | {"atlas.project.json": "{}"})
        self.assertEqual(self.repo.source(new, "other.atlas"), "outside")
        self.assertEqual(self.repo.source(new, MODEL + "/notes.md"), "other")
        self.assertTrue(self.git("ls-tree", new, f"{MODEL}/{DOMAIN}", cwd=self.origin).startswith("100755"))
        self.assertTrue(self.repo.is_ancestor(self.sha, BRANCH))
        self.assertFalse(self.repo.is_ancestor(new, "main"))
        self.assertFalse(self.repo.is_ancestor("1" * 40, "main"))
        latest, base = self.repo.history(BRANCH)
        self.assertEqual(base["sha"], self.sha)
        self.assertEqual(latest["sha"], new)
        self.assertEqual(latest["author"], "Анна")
        self.assertEqual(latest["subject"], "Уточнение")
        self.assertEqual(datetime.fromisoformat(latest["date"]).utcoffset(), timedelta())
        self.assertEqual(self.repo.history(BRANCH, limit=1), [latest])
        self.assertEqual(self.connect().branches()[BRANCH], new)
        self.assertFalse((self.repo.cache / "index").exists())
        self.assertFalse((self.repo.cache / "app.py").exists())

    def test_branch_races(self):
        agent = self.connect("another cache")
        self.repo.create(BRANCH, self.sha)
        with self.assertRaises(Conflict):  # Git сам вернёт успех и статус up-to-date.
            agent.create(BRANCH, self.sha)
        agent.refresh()
        new = self.commit(agent, {DOMAIN: "agent"})
        with self.assertRaises(Conflict):
            self.commit(self.repo, {"tests.atlas": "server"})
        self.repo.refresh()
        with self.assertRaises(Conflict):
            self.commit(self.repo, {"tests.atlas": "server"})
        self.assertEqual(self.repo.branches()[BRANCH], new)
        saved = self.commit(self.repo, {"tests.atlas": "server"}, expected=new)
        self.assertEqual(self.repo.files(saved)[DOMAIN], "agent")
        self.assertEqual(self.repo.files(saved)["tests.atlas"], "server")

    def test_lease_protects_against_rewind_or_delete(self):
        self.repo.create(BRANCH, self.sha)
        new = self.commit(self.repo, {DOMAIN: "agent"})
        ref = f"refs/heads/{BRANCH}"
        # Обычный fast-forward восстановил бы отменённый коммит или удалённую ветку.
        self.git("update-ref", ref, self.sha, cwd=self.origin)
        with self.assertRaises(Conflict):
            self.commit(self.repo, {DOMAIN: "server"}, expected=new)
        self.assertEqual(self.git("rev-parse", ref, cwd=self.origin), self.sha)
        self.git("update-ref", "-d", ref, cwd=self.origin)
        with self.assertRaises(Conflict):
            self.commit(self.repo, {DOMAIN: "server"}, expected=new)
        self.repo.refresh()
        self.assertNotIn(BRANCH, self.repo.branches())

    def test_forbidden_writes(self):
        for name in ["main", "feature", "atlas/", "atlas/.danger", "atlas/a:main",
                     "atlas/a..b", "atlas/a b", "atlas/a.lock", "--mirror", "atlas/*"]:
            with self.subTest(name=name), self.assertRaises(RepoError):
                self.repo.create(name, self.sha)
        self.repo.create(BRANCH, self.sha)
        with self.assertRaises(RepoError):
            self.commit(self.connect("protected", base=BRANCH), {DOMAIN: "change"})
        for changes in [{}, {DOMAIN: "before\n"}, {"../other.atlas": "x"}, {"new.atlas": "x"},
                        {"notes.md": "x"}, {"atlas.project.json": "x"}, {"tests.atlas": "\0"},
                        {"tests.atlas": "a" * (MAX_FILE + 1)}, {DOMAIN: "x", "tests.atlas": 7}]:
            with self.subTest(paths=list(changes)), self.assertRaises(RepoError):
                self.commit(self.repo, changes)
        with self.assertRaises(RepoError):
            self.commit(self.repo, {DOMAIN: "x"}, author="A\nB")
        self.assertEqual(self.git("rev-parse", BRANCH, cwd=self.origin), self.sha)

    def test_unsafe_reads(self):
        for path in ["", "/app.py", "./app.py", "../other.atlas", "a//b", "a\\b",
                     "a:b", ".git/config", "nul\0", "*", "projects", "missing"]:
            with self.subTest(path=path), self.assertRaises(RepoError):
                self.repo.source(self.sha, path)
        for sha in ["HEAD", "--help", self.sha[:7], "main^{tree}", self.sha + ":app.py",
                    self.git("rev-parse", "HEAD^{tree}")]:
            with self.subTest(sha=sha), self.assertRaises(RepoError):
                self.repo.files(sha)
        with self.assertRaises(RepoError):
            self.connect(root="../escape")
        with self.assertRaises(RepoError):
            self.repo.history("--all")
        with self.assertRaises(RepoError):
            self.repo.history("main", 101)

    def test_binary_size_and_symlinks(self):
        (self.work / "large").write_bytes(b"x" * (MAX_FILE + 1))
        (self.work / "binary").write_bytes(b"abc\0\n")
        (self.work / "invalid").write_bytes(b"\xff")
        (self.work / "link").symlink_to("app.py")
        (self.work / "dirlink").symlink_to(MODEL)
        (self.model / "escape.atlas").symlink_to("/etc/passwd")
        sha = self.publish()
        self.repo.refresh()
        for path in ["large", "binary", "invalid", "link", "dirlink/tests.atlas"]:
            with self.subTest(path=path), self.assertRaises(RepoError):
                self.repo.source(sha, path)
        with self.assertRaises(RepoError):
            self.repo.files(sha)
        self.assertEqual(self.repo.source(self.sha, "app.py"), "print(1)\n")

    def test_submodule(self):
        self.git("update-index", "--add", "--cacheinfo", f"160000,{self.sha},{MODEL}/lib")
        self.git("commit", "-qm", "gitlink")
        self.git("push", "-q", "origin", "main")
        self.repo.refresh()
        sha = self.git("rev-parse", "HEAD")
        with self.assertRaises(RepoError):
            self.repo.files(sha)
        with self.assertRaises(RepoError):
            self.repo.source(sha, MODEL + "/lib")

    def test_no_hooks_or_inherited_git_overrides(self):
        marker = self.tmp / "executed"
        for root, name in [(self.origin, "pre-receive"), (self.repo.cache, "pre-push"),
                           (self.repo.cache, "reference-transaction")]:
            hook = root / "hooks" / name
            hook.parent.mkdir(exist_ok=True)
            hook.write_text(f'#!/bin/sh\ntouch "{marker}"\nexit 1\n')
            hook.chmod(0o755)
        with patch.dict(os.environ, GIT_DIR=str(self.work), GIT_INDEX_FILE=str(marker)):
            self.repo.refresh()
            self.repo.create(BRANCH, self.sha)
            self.commit(self.repo, {DOMAIN: "test"})
        self.assertFalse(marker.exists())

    def test_local_root_and_protocols(self):
        (self.work / "atlas.project.json").write_text("{}")
        (self.work / "model.atlas").write_text("model")
        sha = self.publish()
        repo = self.connect(root=".")
        self.assertEqual(repo.files(sha)["model.atlas"], "model")
        for remote in ["https://example.org/org/repo.git", "git@example.org:org/repo.git",
                       "ssh://git@example.org:2222/org/repo.git"]:
            with self.subTest(remote=remote):
                Repo(self.tmp / str(len(remote)), remote, "", "main")
        for remote in ["ext::secret", "http://host/secret", "https://u:secret@host/repo",
                       "https://host/repo?secret", "--secret", "https://example.org/secret"]:
            with self.subTest(remote=remote), self.assertRaises(RepoError) as error:
                Repo(self.repo.cache, remote, "", "main")
            self.assertNotIn("secret", str(error.exception))


if __name__ == "__main__":
    unittest.main()
