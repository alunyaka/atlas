"""Exercise the POSIX setup script with an offline PATH and disposable user files."""

import os
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory
import unittest

from tools.links import check_links


ROOT = Path(__file__).resolve().parents[1]

# Command arguments are tab-separated so a broken quote around a path with
# spaces changes the recorded invocation. Nothing here contacts a daemon.
CLI = r'''#!/bin/sh
name=$(basename "$0")
{
    printf '%s\t%s\t%s\t%s\t%s\t%s' "$PWD" "$DOCKER_CONTEXT" "$BUILDX_BUILDER" "$DOCKER_BUILDKIT" "$BUILDX_CONFIG" "$name"
    for arg do printf '\t%s' "$arg"; done
    printf '\n'
} >> "$LOG"
if test "$name" = docker && test "$1" = compose &&
   test -n "$COMPOSE_PROJECT_NAME$COMPOSE_FILE$COMPOSE_ENV_FILES$COMPOSE_PROFILES"; then
    echo "External Compose configuration leaked" >> "$UNKNOWN"; exit 99
fi
case "$name $*" in
    "uname -s"|"uname ") echo "$SYSTEM" ;;
    "uname -m") echo arm64 ;;
    "rm -rf $TMPDIR/atlas-buildx."????????)
        # Never delegate to rm. Only remove the empty scratch directory.
        if test "$#" -ne 2 || ! rmdir "$2"; then echo "$name $*" >> "$UNKNOWN"; exit 99; fi ;;
    "brew --prefix") echo "$PREFIX" ;;
    "brew --prefix "*) echo "$PREFIX/opt/$2" ;;
    "brew install "*)
        test "$FAIL" != brew || exit 1
        case "$2" in
            docker|colima) ln -s "$STUB" "$BIN/$2" ;;
            docker-compose|docker-buildx)
                mkdir -p "$PREFIX/opt/$2/bin"
                ln -s "$STUB" "$PREFIX/opt/$2/bin/$2" ;;
            *) exit 99 ;;
        esac ;;
    "colima start"*) test "$FAIL" != colima && touch "$ACTIVE" ;;
    "open -g "*) touch "$ACTIVE" ;;
    "docker context show")
        if test -n "$DOCKER_CONTEXT"; then echo "$DOCKER_CONTEXT"
        else echo "$CONTEXT"; fi ;;
    "docker context inspect "*)
        if test "$3" = remote || { test "$3" = colima && test "$FAIL" = remote; }; then echo "ssh://example.invalid"
        else echo "unix://$HOME/$3/docker.sock"; fi ;;
    "docker info"*) test "$CONTEXT" = desktop-linux && test "$FAIL" != asleep || test -f "$ACTIVE" ;;
    "docker compose version"|"docker buildx version")
        test "$CONTEXT" = desktop-linux || test -x "$DOCKER_CONFIG/cli-plugins/docker-$1"
        ;;
    "docker compose up --help") echo '  --wait-timeout'; test "$FAIL" = wait || echo '  --wait' ;;
    "docker buildx inspect "*)
        test "$FAIL" != buildkit || exit 1
        printf 'Driver: docker\nStatus: running\nBuildKit version: v0.34.0\n'
        if test "$FAIL" = builder_error; then echo 'Error: internal-secret'; fi ;;
    "docker volume ls -q --filter name=atlas-demo_demo-data")
        if test -n "$VOLUME$INSTANCE"; then echo atlas-demo_demo-data; fi ;;
    "docker volume inspect --format "*" atlas-demo_demo-data")
        if test "$VOLUME" = foreign; then echo 'atlas:data'; else echo 'atlas-demo:demo-data'; fi ;;
    "docker compose "*" ps -a -q atlas")
        if test -n "$INSTANCE"; then echo aabbccddeeff; fi ;;
    "docker inspect --format "*" aabbccddeeff")
        case "$INSTANCE" in
            demo) echo "$PWD/compose.demo.yaml|atlas-demo_demo-data" ;;
            private) echo "$PWD/compose.demo.yaml,$PWD/compose.internal.yaml|atlas-demo_demo-data" ;;
            combined) echo "$PWD/compose.yaml,$PWD/compose.demo.yaml|atlas-demo_demo-data" ;;
            volume) echo "$PWD/compose.demo.yaml|atlas-data" ;;
            server) echo "$PWD/compose.yaml|atlas-data" ;;
            *) exit 99 ;;
        esac ;;
    "docker compose "*" up "*) test "$FAIL" != up ;;
    "docker compose "*" exec "*) echo "LOCAL_DEMO_INFO" ;;
    *) echo "$name $*" >> "$UNKNOWN"; exit 99 ;;
esac
'''


class MacOSSetupTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory(prefix="Atlas macOS ")
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.repo = self.root / "atlas checkout"
        self.bin = self.root / "bin"
        self.config = self.root / "docker settings"
        for directory in (self.repo, self.bin, self.config):
            directory.mkdir()
        self.log = self.root / "commands"
        self.stub = self.root / "cli"
        self.stub.write_text(CLI)
        self.stub.chmod(0o700)
        # A caller's installed Docker, Homebrew, SSH or credentials must not
        # participate, including when the tests run on a developer's Mac.
        for name in "awk basename cat cut dirname grep head id ln mkdir mktemp readlink rmdir sed sh touch tr".split():
            (self.bin / name).symlink_to(shutil.which(name, path=os.defpath))
        for name in ("uname", "docker", "sudo", "rm", "curl", "open"):
            (self.bin / name).symlink_to(self.stub)
        self.script = self.repo / "setup-macos.sh"
        script = (ROOT / self.script.name).read_text()
        script = script.replace("desktop=/Applications/Docker.app", "desktop=$HOME/Applications/Docker.app")
        script = script.replace(":/opt/homebrew/bin:/usr/local/bin", "")
        self.assertNotIn("/usr/local/bin", script)
        self.assertNotIn("/opt/homebrew/bin", script)
        self.assertNotIn("desktop=/Applications/", script)
        self.script.write_text(script)
        for filename in ("compose.demo.yaml", "compose.internal.yaml", "Dockerfile"):
            shutil.copyfile(ROOT / filename, self.repo / filename)
        self.settings = self.config / "config.json"
        self.settings.write_text('{"auths":{"registry.example.invalid":{}}}\n')
        self.env = dict(PATH=str(self.bin), HOME=str(self.root), TMPDIR=str(self.root),
                        DOCKER_CONFIG=str(self.config), SYSTEM="Darwin", CONTEXT="desktop-linux",
                        LOG=str(self.log), UNKNOWN=str(self.root / "unknown"), STUB=str(self.stub),
                        BIN=str(self.bin), PREFIX=str(self.root / "brew prefix"), ACTIVE=str(self.root / "active"))

    def run_setup(self, *args, ok=True, **env):
        self.log.write_text("")
        result = subprocess.run(
            ["/bin/sh", str(self.script), *args], cwd=self.root, env=self.env | env,
            capture_output=True, text=True, timeout=15,
        )
        self.assertEqual(result.returncode == 0, ok, result.stdout + result.stderr)
        unexpected = Path(self.env["UNKNOWN"])
        if unexpected.exists():
            self.fail("Unexpected CLI invocation: " + unexpected.read_text())
        self.calls = []
        for line in self.log.read_text().splitlines():
            cwd, context, builder, buildkit, scratch, *command = line.split("\t")
            self.calls.append(tuple(command))
            if command[:3] == ["docker", "buildx", "inspect"]:
                self.assertEqual((context, builder, buildkit), (command[3], command[3], "1"))
                self.assertEqual(Path(scratch).parent, self.root)
                self.assertRegex(Path(scratch).name, r"^atlas-buildx\..{8}$")
                self.assertFalse(Path(scratch).exists())
            if command[:2] == ["docker", "compose"] and "-f" in command:
                self.assertEqual(cwd, str(self.repo))
                engine = "colima" if env.get("CONTEXT") == "default" else "desktop-linux"
                self.assertEqual((context, builder, buildkit), (engine, engine, "1"))
                self.assertIn(("docker", "buildx", "inspect", engine, "--bootstrap"), self.calls)
                self.assertEqual(Path(scratch).parent, self.root)
        self.assertEqual(list(self.root.glob("atlas-buildx.*")), [])
        self.assertNotIn("internal-secret", result.stdout + result.stderr)
        return result.stdout + result.stderr

    def compose(self):
        return [cmd[2:] for cmd in self.calls if cmd[:2] == ("docker", "compose") and "-f" in cmd]

    def require_start(self, *options):
        options = ("-p", "atlas-demo", *options)
        volume = ("docker", "volume", "ls", "-q", "--filter", "name=atlas-demo_demo-data")
        ps = ("docker", "compose", *options, "ps", "-a", "-q", "atlas")
        self.assertLess(self.calls.index(volume), self.calls.index(ps))
        self.assertEqual(self.compose(), [
            (*options, "ps", "-a", "-q", "atlas"),
            (*options, "up", "-d", "--build", "--wait"),
            (*options, "exec", "atlas", "python", "-m", "tools.local_demo"),
        ])

    def test_desktop(self):
        original = self.settings.read_bytes()
        self.run_setup()
        self.assertIn(("docker", "compose", "version"), self.calls)
        self.assertIn(("docker", "buildx", "version"), self.calls)
        self.assertIn(("docker", "compose", "up", "--help"), self.calls)
        self.assertIn(("docker", "buildx", "inspect", "desktop-linux", "--bootstrap"), self.calls)
        self.assertEqual(self.compose(), [])
        self.assertFalse(any(c[0] in ("brew", "colima", "open") for c in self.calls))
        desktop = self.root / "Applications/Docker.app"
        desktop.mkdir(parents=True)
        self.run_setup(FAIL="asleep")
        self.assertIn(("open", "-g", str(desktop)), self.calls)
        self.assertEqual(self.compose(), [])
        self.assertEqual(self.settings.read_bytes(), original)

    def test_start(self):
        output = self.run_setup("--start", ATLAS_DEMO_PORT="3177", COMPOSE_PROJECT_NAME="atlas",
                                COMPOSE_FILE="compose.yaml", COMPOSE_ENV_FILES="other.env", COMPOSE_PROFILES="old")
        self.require_start("-f", "compose.demo.yaml")
        self.assertIn("LOCAL_DEMO_INFO", output)
        self.assertIn("http://127.0.0.1:3177/", output)
        # Compose down removed the container but preserved the demo data.
        self.run_setup("--start", VOLUME="owned")
        self.require_start("-f", "compose.demo.yaml")
        self.assertTrue(any(c[:3] == ("docker", "volume", "inspect") for c in self.calls))
        self.assertFalse(any(c[:2] == ("docker", "inspect") for c in self.calls))
        self.run_setup("--start", INSTANCE="demo")
        self.require_start("-f", "compose.demo.yaml")
        self.assertTrue(any(c[:3] == ("docker", "inspect", "--format") for c in self.calls))

    def test_colima(self):
        (self.bin / "docker").unlink()
        (self.bin / "brew").symlink_to(self.stub)
        self.run_setup(CONTEXT="default")
        self.assertCountEqual([c[2] for c in self.calls if c[:2] == ("brew", "install")],
                              ["docker", "docker-compose", "docker-buildx", "colima"])
        self.assertIn(("colima", "start", "--activate=false", "--save-config=false"), self.calls)
        self.assertIn(("docker", "buildx", "inspect", "colima", "--bootstrap"), self.calls)
        for name in ("docker-compose", "docker-buildx"):
            plugin = self.config / "cli-plugins" / name
            self.assertTrue(plugin.is_symlink())
            self.assertEqual(plugin.resolve(), self.stub)
        self.assertEqual(self.compose(), [])

    def test_repeat(self):
        for name in ("brew", "colima", "docker-compose"):
            (self.bin / name).symlink_to(self.stub)
        original = self.settings.read_bytes()
        self.run_setup("--start", CONTEXT="default")
        self.require_start("-f", "compose.demo.yaml")
        links = self.config / "cli-plugins"
        self.assertEqual(os.readlink(links / "docker-compose"), str(self.bin / "docker-compose"))
        self.assertEqual([c[2] for c in self.calls if c[:2] == ("brew", "install")], ["docker-buildx"])
        before = {p.name: (p.lstat().st_ino, os.readlink(p)) for p in links.iterdir()}
        self.run_setup(CONTEXT="default", DOCKER_CONTEXT="colima")
        self.assertFalse(any(c[:2] in (("brew", "install"), ("colima", "start")) for c in self.calls))
        self.assertEqual(self.settings.read_bytes(), original)
        self.assertEqual(before, {p.name: (p.lstat().st_ino, os.readlink(p)) for p in links.iterdir()})
        self.assertEqual(self.compose(), [])
        broken = links / "docker-compose"
        broken.unlink()
        broken.symlink_to("user-provided-missing-plugin")
        self.run_setup("--start", CONTEXT="default", ok=False)
        self.assertEqual(os.readlink(broken), "user-provided-missing-plugin")
        self.assertEqual(self.compose(), [])

    def test_remote(self):
        for env in ({"DOCKER_HOST": "tcp://example.invalid:2376"}, {"BUILDKIT_HOST": "tcp://example.invalid"},
                    {"BUILDX_BUILDER": "remote"}, {"DOCKER_CONTEXT": "remote"}):
            with self.subTest(env=env):
                self.run_setup("--start", ok=False, **env)
                self.assertFalse(any(c[0] in ("brew", "colima") or c[:2] in
                                     (("docker", "info"), ("docker", "buildx"), ("docker", "compose"))
                                     for c in self.calls))
        # A local engine can also change the selected context at startup.
        (self.bin / "brew").symlink_to(self.stub)
        self.run_setup("--start", CONTEXT="default", FAIL="remote", ok=False)
        self.assertTrue(any(c[:3] == ("docker", "context", "inspect") and c[3] == "colima"
                            for c in self.calls))
        self.assertEqual(self.calls.count(("docker", "info")), 1)
        self.assertEqual(self.compose(), [])

    def test_failures(self):
        self.run_setup("--start", SYSTEM="Linux", ok=False)
        self.assertFalse(any(c[0] == "docker" for c in self.calls))
        self.run_setup("--invalid", ok=False)
        self.assertFalse(any(c[0] == "docker" for c in self.calls))
        for failure in ("wait", "buildkit", "builder_error", "up"):
            with self.subTest(failure=failure):
                self.run_setup("--start", FAIL=failure, ok=False)
                self.assertEqual(len(self.compose()), 2 if failure == "up" else 0)
        self.run_setup("--start", VOLUME="foreign", ok=False)
        self.assertTrue(any(c[:3] == ("docker", "volume", "inspect") for c in self.calls))
        self.assertEqual(self.compose(), [])
        for instance in ("server", "volume", "private", "combined"):
            with self.subTest(instance=instance):
                self.run_setup("--start", INSTANCE=instance, ok=False)
                self.assertEqual(self.compose(), [
                    ("-p", "atlas-demo", "-f", "compose.demo.yaml", "ps", "-a", "-q", "atlas"),
                ])
                self.assertTrue(any(c[:3] == ("docker", "inspect", "--format") for c in self.calls))
        (self.bin / "docker").unlink()
        self.run_setup("--start", ok=False)
        self.assertFalse(self.compose())
        (self.bin / "brew").symlink_to(self.stub)
        self.run_setup("--start", FAIL="brew", ok=False)
        self.assertIn(("brew", "install", "docker"), self.calls)
        self.assertFalse(self.compose())

    def test_internal(self):
        private = self.repo / ".atlas-build"
        shutil.copytree(ROOT / "deploy/internal.example", private)
        (private / "apt.auth.conf").write_text("internal-secret")
        for instance in ("", "private"):
            with self.subTest(instance=instance):
                self.run_setup("--start", INSTANCE=instance)
                self.require_start("--env-file", ".atlas-build/build.env",
                                   "-f", "compose.demo.yaml", "-f", "compose.internal.yaml")
        (self.bin / "brew").symlink_to(self.stub)
        self.run_setup("--start", CONTEXT="default", ok=False)
        self.assertFalse(any(c[:2] == ("brew", "install") for c in self.calls))
        self.assertEqual(self.compose(), [])
        (private / "ca.pem").unlink()
        self.run_setup("--start", ok=False)
        self.assertEqual(self.compose(), [])


class ShellLinkTests(unittest.TestCase):
    def test_shell_links(self):
        with TemporaryDirectory() as work:
            path = Path(work) / "setup-macos.sh"
            path.write_text("# disabled() {\nonly_called\nprepare_demo() {\n    exit 1\n}\n")

            def check(handler):
                binding = {"handler": handler, "source": "setup-macos.sh"}
                return check_links({"implements": {"Demo.setup": binding}, "tests": {}}, work)

            self.assertEqual(check("prepare_demo"), [])
            for name in ("disabled", "only_called"):
                with self.subTest(name=name):
                    self.assertIn(name, check(name)[0])
