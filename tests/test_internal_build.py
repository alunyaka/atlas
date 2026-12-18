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

    def prepare_inspection(self):
        self.env = {k: v for k, v in os.environ.items() if not k.startswith(("COMPOSE_", "ATLAS_", "GIT_"))}
        self.env.update(PYTHONPATH=str(ROOT), GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1")
        subprocess.run(["git", "init", "-q", "--template="], cwd=self.root, env=self.env, check=True)
        for name in ("apt.auth.conf", "pip.netrc"):
            (self.private / name).write_text("build-access-sentinel", encoding="ascii")
        settings = self.settings.read_text(encoding="utf-8").replace("registry.example.org", "private-registry.invalid")
        self.settings.write_text(settings, encoding="utf-8")
        return settings

    def inspect(self, reason=None, **overrides):
        import sys

        result = subprocess.run(
            [sys.executable, "-B", "-m", "tools.check_build"],
            cwd=self.root, env=self.env | overrides, capture_output=True, text=True, timeout=50,
        )
        output = result.stdout + result.stderr
        for forbidden in ("build-access-sentinel", "private-registry.invalid", "Traceback", '"services":'):
            self.assertNotIn(forbidden, output)
        self.assertEqual(result.returncode, 1 if reason else 0, output)
        if reason:
            self.assertFalse(result.stdout.strip())
            self.assertIn(reason, result.stderr)
        return result

    def test_inspect_build_passes_for_both_modes(self):
        template = self.prepare_inspection()
        for base in ("compose.demo.yaml", "compose.yaml"):
            with self.subTest(base=base):
                self.settings.write_text(template.replace("compose.demo.yaml", base), encoding="utf-8")
                result = self.inspect()
                self.assertEqual(result.stdout.strip(), "Проверка пройдена · " + base)
                self.assertFalse(result.stderr.strip())

    def test_inspect_build_rejects_unsafe_configuration(self):
        self.prepare_inspection()
        override = self.root / "compose.internal.yaml"
        original = override.read_text(encoding="utf-8")
        for reason, before, after in (
            ("Docker Compose", "ATLAS_BUILD_MODE: internal", "ATLAS_BUILD_MODE: ${ATLAS_MISSING:?build-access-sentinel}"),
            ("сервис", "pull_policy: never", "pull_policy: never\n    read_only: false"),
            ("секрет", "        - proxy_ca\n", ""),
            ("секрет", "./.atlas-build/ca.pem", "./.atlas-build/pip.netrc"),
            ("режим", "ATLAS_BUILD_MODE: internal", "ATLAS_BUILD_MODE: public"),
        ):
            with self.subTest(setting=before):
                self.assertIn(before, original)
                override.write_text(original.replace(before, after), encoding="utf-8")
                self.inspect(reason)
        override.write_text(original, encoding="utf-8")

        for variable in ("COMPOSE_FILE", "COMPOSE_PATH_SEPARATOR", "ATLAS_PYTHON_IMAGE"):
            with self.subTest(variable=variable):
                self.inspect("окружения", **{variable: "build-access-sentinel"})

        for file in list(self.private.iterdir()):
            with self.subTest(missing=file.name):
                saved = file.rename(self.root / file.name)
                try:
                    self.inspect("файлов в .atlas-build")
                finally:
                    saved.rename(file)
        netrc = self.private / "pip.netrc"
        outside = netrc.rename(self.root / "external.netrc")
        netrc.symlink_to(outside)
        try:
            self.inspect("символьных ссылок")
        finally:
            netrc.unlink()
            outside.rename(netrc)

        ignore = self.root / ".gitignore"
        rules = ignore.read_bytes()
        ignore.write_bytes(b"")
        self.inspect("Git игнорирует")
        ignore.write_bytes(rules)
        self.inspect()
        subprocess.run(["git", "add", "-f", ".atlas-build/pip.netrc"], cwd=self.root, env=self.env, check=True)
        self.inspect("Git отслеживает")
