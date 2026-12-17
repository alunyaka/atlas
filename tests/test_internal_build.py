"""Validate the documented setup with Docker Compose, without pulling or building images."""

import json
import os
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory
import unittest


ROOT = Path(__file__).resolve().parents[1]


class InternalBuildTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not shutil.which("docker") or subprocess.run(
            ["docker", "compose", "version"], capture_output=True, timeout=20
        ).returncode:
            raise unittest.SkipTest("Docker Compose v2 is required to check the build configuration")

    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name).resolve()
        for file in ("compose.yaml", "compose.demo.yaml", "compose.internal.yaml", ".gitignore"):
            shutil.copyfile(ROOT / file, self.root / file)
        self.private = self.root / ".atlas-build"
        shutil.copytree(ROOT / "deploy/internal.example", self.private)
        self.settings = self.private / "build.env"

    def config(self, *args):
        result = subprocess.run(
            ["docker", "compose", *args, "config", "--format", "json"],
            cwd=self.root,
            env={k: v for k, v in os.environ.items() if not k.startswith(("COMPOSE_", "ATLAS_"))},
            capture_output=True,
            text=True,
            timeout=20,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        return json.loads(result.stdout)

    def test_private_build_preserves_service_and_mounts_secrets_only_while_building(self):
        self.assertFalse((self.private / "ca.pem").read_bytes())
        for file in ("apt.auth.conf", "pip.netrc"):
            path = self.private / file
            self.assertFalse(path.read_bytes())
            path.write_text("build-access-sentinel", encoding="ascii")
        template = self.settings.read_text(encoding="utf-8")
        for base in ("compose.demo.yaml", "compose.yaml"):
            with self.subTest(base=base):
                self.settings.write_text(template.replace("compose.demo.yaml", base), encoding="utf-8")
                public = self.config("-f", base)
                private = self.config("--env-file", ".atlas-build/build.env")
                self.assertNotIn("build-access-sentinel", json.dumps(private))
                self.assertEqual(public["name"], private["name"])
                self.assertEqual(public["volumes"], private["volumes"])
                old = public["services"]["atlas"]
                new = private["services"]["atlas"]
                self.assertNotIn("secrets", old.pop("build"))
                self.assertEqual(new.pop("pull_policy"), "never")
                build = new.pop("build")
                self.assertEqual(old, new)
                self.assertEqual(build["args"]["ATLAS_BUILD_MODE"], "internal")
                self.assertTrue(build["args"]["ATLAS_PYTHON_IMAGE"].startswith("registry.example.org/"))
                sources = {entry["source"] for entry in build["secrets"]}
                self.assertEqual(sources, {"apt_sources", "apt_auth", "pip_index", "pip_netrc", "proxy_ca"})
                for name in sources:
                    path = Path(private["secrets"][name]["file"])
                    self.assertEqual(path.parent.resolve(), self.private)
                    self.assertTrue(path.is_file())

    def test_local_files_are_ignored(self):
        subprocess.run(["git", "init", "-q", "--template="], cwd=self.root, check=True)
        files = [p.relative_to(self.root).as_posix() for p in self.private.iterdir()]
        ignored = subprocess.check_output(["git", "check-ignore", *files], cwd=self.root, text=True)
        self.assertEqual(set(ignored.splitlines()), set(files))
