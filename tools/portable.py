"""Build the offline first-run bundle from one committed Git snapshot."""

import hashlib
from html import escape
import os
from pathlib import Path
import re
import subprocess
import sys
from tempfile import TemporaryDirectory
from urllib.parse import urlsplit
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo


GUIDE = "START-HERE.md"
TASK = "AGENT-TASK.txt"
HTML = "START-HERE.html"
REQUIRED = {
    GUIDE, TASK, "README.md", "LICENSE", ".dockerignore", "AtlasKit/PROMPT.md",
    "AtlasKit/tools/agent.py", "tools/web.py", "examples/storefront/shopping.atlas",
}

STYLE = """
body { font: 17px/1.62 system-ui, sans-serif; color: #252e3a; background: #fbfaf6;
       max-width: 860px; margin: auto; padding: 36px 24px 80px; overflow-wrap: anywhere }
h1,h2,h3 { color: #172846; letter-spacing: -.025em; line-height: 1.25 }
h2 { margin-top: 44px; padding-top: 12px; border-top: 1px solid #d4d9d9 }
small { color: #8e402d; font-weight: bold; letter-spacing: .1em }
a { color: #1e5f88; text-underline-offset: 3px }
pre { font-size: 14px; background: #e9eff1; border-radius: 8px; padding: 16px; white-space: pre-wrap }
code { font-size: .92em; color: #113954 }
table { width: 100%; border-collapse: collapse }
td,th { padding: 8px; border-bottom: 1px solid #cad3d5; text-align: left }
li { margin: 6px 0 }
nav { font-size: 15px }
@media print { body { font-size: 11pt; padding: 0 } nav { display: none }
               pre { font-size: 9pt } h2,h3 { break-after: avoid } pre,tr { break-inside: avoid } }
"""


def _git(root, *args):
    return subprocess.check_output(["git", *args], cwd=root, env=dict(os.environ, TZ="UTC"))


def _guide(text, sha, files):
    """At the ZIP root the sources live one level down. The agent task stays adjacent."""
    def relocate(match):
        href = match[1]
        url = urlsplit(href)
        if url.scheme or url.netloc or not url.path or url.path == TASK:
            return match[0]
        if url.path not in files:
            raise ValueError(f"{GUIDE}: missing target {href}")
        return f"](atlas/{href})"

    title, body = text.split("\n", 1)
    body = re.sub(r"\]\(([^)\s]+)\)", relocate, body)
    return f"{title}\n\nВерсия Atlas — `{sha}`.\n{body}"


def _html(markdown, task, sha):
    body = subprocess.check_output(
        ["pandoc", "--from=gfm", "--to=html5", "--wrap=none", "--no-highlight"],
        input=markdown, encoding="utf-8",
    )
    links = "".join(f'<li><a href="#{key}">{title}</a></li>'
                    for key, title in re.findall(r'<h2 id="([^"]+)">(.*?)</h2>', body))
    body = body.replace("<h2 ", f"<nav><ul>{links}</ul></nav><h2 ", 1)
    return f"""<!doctype html>
<html lang="ru"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Atlas · Первый запуск</title><style>{STYLE}</style></head>
<body><small>ATLAS &nbsp; / &nbsp; {sha[:12]}</small>
{body}
<h2>Текст для рабочего агента</h2><pre>{escape(task)}</pre>
</body></html>
"""


def build(root: Path, output: Path) -> Path:
    """Keep the tracked tree intact, including dotfiles, templates and executable modes."""
    sha = _git(root, "rev-parse", "HEAD").decode().strip()
    output.mkdir(parents=True, exist_ok=True)
    target = output / f"Atlas-{sha[:12]}.zip"
    with TemporaryDirectory(dir=output) as tmp:
        archive = Path(tmp) / target.name
        _git(root, "archive", "--format=zip", "--prefix=atlas/", "-o", str(archive.resolve()), sha)
        with ZipFile(archive, "a") as bundle:
            files = {name.removeprefix("atlas/") for name in bundle.namelist()}
            if missing := REQUIRED - files:
                raise ValueError("Missing bundle inputs: " + ", ".join(sorted(missing)))
            task = bundle.read("atlas/" + TASK)
            guide = _guide(bundle.read("atlas/" + GUIDE).decode(), sha, files)
            html = _html(guide, task.decode(), sha)
            timestamp = bundle.getinfo("atlas/" + GUIDE).date_time
            for name, content in ((TASK, task), (GUIDE, guide), (HTML, html)):
                bundle.writestr(ZipInfo(name, timestamp), content, compress_type=ZIP_DEFLATED)
        verify(root, archive)
        archive.replace(target)
    return target


def verify(root: Path, archive: Path) -> None:
    """Check all files against HEAD and re-render the instructions on the same builder."""
    sha = _git(root, "rev-parse", "HEAD").decode().strip()
    algorithm = "sha1" if len(sha) == 40 else "sha256"
    tracked = {}
    for record in _git(root, "ls-tree", "-rz", sha).split(b"\0"):
        if record:
            header, path = record.decode().split("\t", 1)
            mode, kind, oid = header.split()
            if kind != "blob" or mode not in {"100644", "100755"}:
                raise ValueError(f"Unexpected Git entry: {path}")
            tracked[path] = oid

    with ZipFile(archive) as bundle:
        names = [entry.filename for entry in bundle.infolist() if not entry.is_dir()]
        expected = {"atlas/" + path for path in tracked} | {GUIDE, TASK, HTML}
        if len(names) != len(expected) or set(names) != expected or not REQUIRED <= tracked.keys():
            raise ValueError("Unexpected bundle contents")
        for path, oid in tracked.items():
            data = bundle.read("atlas/" + path)
            # Git hashes the blob header together with the contents.
            if hashlib.new(algorithm, f"blob {len(data)}\0".encode() + data).hexdigest() != oid:
                raise ValueError(f"File differs from Git: {path}")
        guide = _guide(bundle.read("atlas/" + GUIDE).decode(), sha, tracked)
        task = bundle.read("atlas/" + TASK)
        html = bundle.read(HTML).decode()
        if (bundle.read(GUIDE).decode() != guide or bundle.read(TASK) != task
                or html != _html(guide, task.decode(), sha)):
            raise ValueError("Incorrect first-run instructions")


if __name__ == "__main__":
    root = Path(__file__).resolve().parents[1]
    if len(sys.argv) != 2 or not (root / ".git").exists():
        sys.exit("Run python3 -m tools.portable OUTPUT from a Git checkout of Atlas")
    package = build(root, Path(sys.argv[1]))
    with package.open("rb") as stream:
        print(f"{hashlib.file_digest(stream, 'sha256').hexdigest()}  {package}")
