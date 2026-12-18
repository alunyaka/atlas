"""Opt-in Linux test of the shipped Compose images and the interactive updater."""

import hashlib
import json
import os
from pathlib import Path
import secrets
import socket
import subprocess
import tempfile
import unittest
from urllib.parse import urlencode

from tools.atlas import load
from tools.links import permalink
from tools.local_demo import LocalAtlas, verify
from tools.seed import SAMPLE_LINKS


ROOT = Path(__file__).resolve().parents[1]
# Last release before update-demo.sh and refs/atlas-demo/installed. Keep the
# migration meaningful even when two consecutive pushes have identical demos.
LEGACY = "053e6c379def5c7071c8abb2b506464b5d4276e7"


def output(*args, **kwargs):
    return subprocess.check_output(args, text=True, timeout=120, **kwargs).strip()


def update(project, password, env):
    """Give Compose a terminal. Its read-only preflight can consume piped input."""
    command = f"sh update-demo.sh -p {project}"  # project is generated here, never user input
    prompt = "Пароль администратора demo:".encode()
    with subprocess.Popen(
        ["timeout", "--kill-after=15s", "300s", "script", "-qefc", command, "/dev/null"],
        cwd=ROOT, env=env,
        stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
    ) as process:
        transcript = bytearray()
        sent = False
        while chunk := process.stdout.read1(8192):
            transcript.extend(chunk)
            if not sent and prompt in transcript:
                process.stdin.write((password + "\n").encode())
                process.stdin.flush()
                sent = True
        if process.wait() or not sent:
            message = transcript.decode(errors="replace").replace(password, "***")
            raise AssertionError(f"Update failed (prompt seen: {sent})\n{message[-3000:]}")
        if password.encode() in transcript:
            raise AssertionError("The password was echoed by the updater")


@unittest.skipUnless(os.environ.get("ATLAS_COMPOSE_E2E") == "1", "requires a disposable Docker Compose project")
class ComposeUpgradeTests(unittest.TestCase):
    def compose(self, *args, cwd=ROOT, **kwargs):
        return output(*self.command, *args, cwd=cwd, env=self.env, **kwargs)

    def inside(self, *args):
        return self.compose("exec", "-T", "atlas", *args)

    def check_service(self):
        cid = self.compose("ps", "-q", "atlas")
        container = json.loads(output("docker", "inspect", cid))[0]
        self.assertEqual(container["State"]["Health"]["Status"], "healthy")
        self.assertIn("ATLAS_RUN_RETENTION_DAYS=47", container["Config"]["Env"])
        self.assertEqual(container["HostConfig"]["PortBindings"]["3000/tcp"],
                         [{"HostIp": "127.0.0.1", "HostPort": str(self.api.port)}])
        mounts = {mount["Destination"]: mount for mount in container["Mounts"]}
        self.assertEqual(mounts["/data"]["Name"], self.project + "_demo-data")
        self.assertNotIn("/app", mounts)
        self.assertTrue(self.api.call("/healthz")["ok"])
        return container["Image"]

    def history(self):
        # Read the real volume. Hash rows inside the service, never log key material.
        return self.inside("python", "-c", """
import hashlib, sqlite3, subprocess
from pathlib import Path
with sqlite3.connect('file:/data/atlas.sqlite?mode=ro', uri=True) as db:
    for table in ('publications', 'runs', 'evidence', 'layer_keys'):
        rows = db.execute('SELECT * FROM ' + table + ' ORDER BY rowid').fetchall()
        print(table, hashlib.sha256(repr(rows).encode()).hexdigest())
for path in sorted(Path('/data/samples').glob('*.git')):
    subprocess.run(['git', '-C', path, 'show-ref'], check=True)
""")

    def test_upgrade_existing_volume(self):
        self.assertFalse((ROOT / ".atlas-build").exists(), "Use a clean checkout for the public Docker build")
        self.project = "atlas-ci-" + secrets.token_hex(8)
        self.command = ["docker", "compose", "-p", self.project, "-f", "compose.demo.yaml"]
        self.env = {k: v for k, v in os.environ.items() if not k.startswith(("ATLAS_", "COMPOSE_"))}
        self.env["COMPOSE_ANSI"] = "never"
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            self.api = LocalAtlas(sock.getsockname()[1])
        password = secrets.token_urlsafe(24)
        old = Path(self.enterContext(tempfile.TemporaryDirectory()))
        subprocess.run(["git", "archive", LEGACY, "-o", old / "old.tar"], cwd=ROOT, check=True)
        subprocess.run(["tar", "-xf", "old.tar"], cwd=old, check=True)
        volume = self.project + "_demo-data"
        self.assertNotIn(volume, output("docker", "volume", "ls", "-q").splitlines())
        self.addCleanup(self.compose, "down", "-v", "--remove-orphans", cwd=old)

        print(f"Starting {LEGACY} on {volume}", flush=True)
        initial = dict(self.env, ATLAS_DEMO_PORT=str(self.api.port), ATLAS_RUN_RETENTION_DAYS="47")
        subprocess.run([*self.command, "up", "-d", "--build", "--wait", "atlas"],
                       cwd=old, env=initial, check=True, timeout=600)
        old_image = self.check_service()
        self.compose("exec", "-T", "atlas", "python", "-m", "tools.local_demo",
                     input=(password + "\n") * 2)
        self.inside("python", "-c", """
from pathlib import Path
import shutil
from tools.admin import Store
root = Path('/data')
shutil.copytree(root / 'samples/helpdesk.git', root / 'custom.git')
state = Store(root)
state.register('custom', str(root / 'custom.git'), 'atlas', 'main')
state.grant('demo', 'custom', 'owner')
state.grant('demo', 'storefront', 'viewer')
""")
        api = self.api
        api.login(password)
        custom = api.call("/api/workspace?project=custom")["source"]["revision"]
        original = api.call("/api/workspace?project=atlas")["source"]["revision"]
        branch = api.call("/api/create?project=atlas", {"revision": original})["branch"]
        query = urlencode({"project": "atlas", "branch": branch})
        files = "/api/files?" + query
        path = "engineering/analysis.atlas"
        base = api.call(files)["files"][path]
        draft = {"revision": original, "changes": {path: base + "\n# local draft\n"}, "base": {path: base}}
        api.call("/api/draft?" + query, draft)
        version = api.call("/api/workspace?project=market-ci")["source"]["layout"]
        api.call("/api/layer-key", {"project": "market-ci", "version": version, "layer": "tests", "action": "issue"})
        keys = self.inside("python", "-c", KEY_DIGEST)
        api.call("/api/logout", {})

        print("Building candidate with --pull --no-cache while the legacy service is running", flush=True)
        subprocess.run([*self.command, "build", "--pull", "--no-cache", "atlas"],
                       cwd=ROOT, env=self.env, check=True, timeout=600)
        self.assertEqual(self.check_service(), old_image)
        expected = load(ROOT / "examples/atlas")["tests"]
        for attempt in (1, 2):
            print(f"Running sh update-demo.sh (pass {attempt})", flush=True)
            update(self.project, password, self.env)
            self.assertNotEqual(self.check_service(), old_image)
            self.assertEqual(self.inside("sha256sum", "/app/update-demo.sh").split()[0],
                             hashlib.sha256((ROOT / "update-demo.sh").read_bytes()).hexdigest())
            api.login(password)
            verify(api)
            self.assertEqual(api.call("/api/workspace?project=custom")["source"]["revision"], custom)
            self.assertEqual(set(api.call("/api/workspace?project=storefront")["source"]["access"].values()), {"read"})
            working = api.call(files)
            self.assertEqual(working["revision"], original)
            self.assertEqual(working["draft"], draft)
            self.assertEqual(self.inside("python", "-c", KEY_DIGEST), keys)
            workspace = api.call("/api/workspace?project=atlas")
            current = workspace["source"]["revision"]
            self.assertNotEqual(current, original)
            self.inside("git", "-C", "/data/samples/atlas.git", "merge-base", "--is-ancestor", original, current)
            links = workspace["source"]["references"]
            self.assertEqual(set(workspace["model"]["tests"]), set(expected))
            self.assertEqual(set(links), set(expected))
            if attempt == 1:
                # A syntactically valid permalink can still target yesterday's test file.
                pins = {link["sha"] for link in links.values()}
                self.assertEqual(len(pins), 1)
                pin = pins.pop()
                self.assertRegex(pin, r"^[0-9a-f]{40}$")
                for filename, blob in SAMPLE_LINKS["atlas"].items():
                    self.assertEqual(output("git", "rev-parse", f"{pin}:{filename}", cwd=ROOT), blob)
            for name, test in expected.items():
                self.assertEqual(links[name]["url"], permalink(
                    "https://github.com/alunyaka/atlas", "github", pin, test["marker"]
                ))
            api.call("/api/logout", {})
            if attempt == 1:
                history = self.history()
            else:
                self.assertEqual(self.history(), history)
            print(f"{volume}: {original[:10]} -> {current[:10]}, {len(links)} test links, data preserved", flush=True)


KEY_DIGEST = """
import hashlib, sqlite3
with sqlite3.connect('file:/data/atlas.sqlite?mode=ro', uri=True) as db:
    key, = db.execute("SELECT token FROM layer_keys WHERE project='market-ci' AND layer='tests'").fetchone()
    print(hashlib.sha256(key.encode()).hexdigest())
"""
