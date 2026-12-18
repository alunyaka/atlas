"""Build a real committed snapshot and exercise the extracted kit without site packages."""

from html import unescape
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from urllib.parse import unquote, urlsplit
from zipfile import ZipFile

from tools import portable


ROOT = Path(__file__).resolve().parents[1]
GUIDE = "START-HERE.md"
TASK = "AGENT-TASK.txt"
PAGE = "START-HERE.html"


def local_paths(markdown):
    for href in re.findall(r"\]\(([^)]+)\)", markdown):
        url = urlsplit(href)
        if not url.scheme and not url.netloc and url.path:
            yield unquote(url.path)


class PortableTests(unittest.TestCase):
    def snapshot(self, *, include_task=True):
        temp = TemporaryDirectory(prefix="Atlas bundle ")
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name) / "source tree"
        self.root.mkdir()
        self.output = Path(temp.name) / "output dir"
        paths = {GUIDE, TASK, "tools/portable.py", "tests/test_portable.py"}
        if (ROOT / ".git").exists():
            tracked = subprocess.check_output(["git", "ls-files", "-z"], cwd=ROOT)
            paths.update(os.fsdecode(name) for name in tracked.split(b"\0") if name)
        else:
            # The downloaded kit has no .git. Keep the fixture limited to public inputs.
            paths.update({".dockerignore", "LICENSE", "README.md", "tools/web.py",
                          "AtlasKit/PROMPT.md", "examples/storefront/shopping.atlas"})
            paths.update(local_paths((ROOT / GUIDE).read_text(encoding="utf-8")))
            for directory in ("AtlasKit/tools", "AtlasKit/examples/quantity"):
                paths.update(path.relative_to(ROOT).as_posix() for path in (ROOT / directory).rglob("*")
                             if path.suffix in {".py", ".md", ".atlas", ".json"})
        if not include_task:
            paths.remove(TASK)
        for name in paths:
            source = ROOT / name
            if source.resolve().is_relative_to(ROOT) and source.is_file() and not source.is_symlink():
                target = self.root / name
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(source, target)

        def git(*args):
            return subprocess.check_output(
                ["git", "-c", "user.name=Atlas", "-c", "user.email=atlas@example.org",
                 "-c", "core.hooksPath=/dev/null", "-c", "core.autocrlf=false", *args],
                cwd=self.root, timeout=30,
                env={"PATH": os.environ["PATH"], "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1"},
            )

        git("init", "--quiet")
        git("add", "--force", ".")
        git("commit", "--quiet", "-m", "Portable Atlas fixture")
        self.sha = git("rev-parse", "HEAD").decode().strip()
        self.files = {os.fsdecode(path) for path in git("ls-files", "-z").split(b"\0") if path}

    @unittest.skipUnless(shutil.which("pandoc"), "Pandoc is required on the archive builder")
    def test_bundle(self):
        self.snapshot()
        prompt = (self.root / TASK).read_bytes()
        guide = (self.root / GUIDE).read_bytes()
        (self.root / TASK).write_bytes(b"uncommitted instructions")
        (self.root / GUIDE).write_bytes(b"local guide")
        (self.root / ".env").write_bytes(b"local configuration")
        (self.root / "untracked.txt").write_bytes(b"work in progress")

        archive = portable.build(self.root, self.output)
        self.assertEqual(archive, self.output / f"Atlas-{self.sha[:12]}.zip")
        portable.verify(self.root, archive)
        work = self.output / "clean unpack"
        with ZipFile(archive) as z:
            self.assertIsNone(z.testzip())
            files = [entry.filename for entry in z.infolist() if not entry.is_dir()]
            self.assertCountEqual(files, [GUIDE, TASK, PAGE, *("atlas/" + p for p in self.files)])
            self.assertIn("atlas/.dockerignore", files)
            self.assertFalse(any(".git" in Path(name).parts for name in z.namelist()))
            self.assertEqual(z.read("atlas/" + GUIDE), guide)
            self.assertEqual(z.read("atlas/" + TASK), prompt)
            self.assertEqual(z.read(TASK), prompt)
            markdown = z.read(GUIDE).decode()
            self.assertIn(self.sha, markdown)
            targets = set(local_paths(markdown))
            self.assertIn("atlas/AtlasKit/PROMPT.md", targets)
            self.assertIn(TASK, targets)
            self.assertLessEqual(targets, set(files))
            page = z.read(PAGE).decode()
            self.assertIn(self.sha, page)
            self.assertIn(prompt.decode().strip(), unescape(page))
            link = 'href="atlas/AtlasKit/PROMPT.md"'
            self.assertIn(link, page)
            self.assertIn("<nav>", page)
            self.assertIn("<style>", page)
            self.assertNotRegex(page, r"(?i)<(?:script|link|iframe)\b")
            z.extractall(work)

        kit = work / "atlas" / "AtlasKit"
        project = work / "my project"
        shutil.copytree(kit / "examples/quantity", project)
        result = subprocess.run(
            [sys.executable, "-B", "-S", "../atlas/AtlasKit/tools/agent.py", "validate",
             "--model", "atlas-v1", "--check-links", ".", "--json"],
            cwd=project, env={"PATH": os.environ["PATH"]}, capture_output=True, text=True, timeout=20,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        answer = json.loads(result.stdout)
        self.assertEqual(answer["status"], "ok")
        self.assertIs(answer["links_checked"], True)
        self.assertEqual(answer["counts"]["tests"], 1)

        # Keep the filename and ZIP checksums valid. Only the snapshot comparison should fail.
        wrong_page = page.replace(link, 'href="atlas/AtlasKit/absent.md"', 1).encode()
        for path, replacement in ((TASK, None), ("atlas/tools/web.py", b"wrong content"), (PAGE, wrong_page)):
            with self.subTest(path=path):
                bad = work / archive.name
                with ZipFile(archive) as source, ZipFile(bad, "w") as target:
                    target.comment = source.comment
                    for entry in source.infolist():
                        data = replacement if entry.filename == path else source.read(entry)
                        if data is not None:
                            target.writestr(entry, data)
                with ZipFile(bad) as z:
                    self.assertIsNone(z.testzip())
                with self.assertRaises(ValueError):
                    portable.verify(self.root, bad)

    def test_missing(self):
        self.snapshot(include_task=False)
        self.assertNotIn(TASK, self.files)
        shutil.copyfile(ROOT / TASK, self.root / TASK)
        with self.assertRaises(ValueError):
            portable.build(self.root, self.output)
        self.assertFalse(list(self.output.glob("*.zip")))
