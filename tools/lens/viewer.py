"""Read-only local HTTP viewer. Imported snapshots never grant source access."""
from hashlib import sha256
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit, parse_qs

from .core import MAX_FILE, encode, git, local_file

ROOT = Path(__file__).resolve().parent
ASSETS = ROOT.parents[1] / "web" / "assets"
STATIC = {
    "/": (ROOT / "view.html", "text/html"),
    "/view.js": (ROOT / "view.js", "text/javascript"),
    "/view.css": (ROOT / "view.css", "text/css"),
    **{"/assets/" + name: (ASSETS / name, "image/svg+xml" if name.endswith(".svg") else "font/woff2")
       for name in ("atlas.svg", "icons.svg", "inter-latin-wght-normal.woff2", "inter-cyrillic-wght-normal.woff2")},
}


def _reader(snapshot, repo):
    if not snapshot or not repo:
        return lambda _: None
    paths = {node["id"]: node["path"] for node in snapshot["nodes"]}
    hashes = {node["path"]: node["digest"] for node in snapshot["nodes"] if node["kind"] == "file"}

    def read(key):
        path = paths.get(key)
        if path not in hashes:
            return None
        try:
            if snapshot["mode"] == "worktree":
                raw = local_file(repo, path)
            else:
                raw = git(repo, "cat-file", "blob", snapshot["revision"] + ":" + path, limit=MAX_FILE)
            if sha256(raw).hexdigest() != hashes[path]:
                return None
            return dict(text=raw.decode("utf-8-sig"), path=path)
        except (ValueError, OSError):
            return None
    return read


def server(doc, repo=None, base=None, port=0):
    body = encode(doc)
    readers = {"head": _reader(doc, repo), "base": _reader(base, repo)}

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, fmt, *args):
            pass

        def respond(self, status, data=b"", mime="application/json"):
            self.send_response(status)
            self.send_header("Content-Type", mime + ("; charset=utf-8" if mime.startswith("text/") else ""))
            self.send_header("Content-Length", str(len(data)))
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header("Cross-Origin-Resource-Policy", "same-origin")
            self.send_header("Content-Security-Policy", "default-src 'self'; base-uri 'none'; "
                             "frame-ancestors 'none'; object-src 'none'; form-action 'none'")
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self):
            if (self.headers.get("Host") != f"127.0.0.1:{self.server.server_port}"
                    or self.headers.get("Sec-Fetch-Site") not in (None, "none", "same-origin")):
                return self.respond(403)
            try:
                url = urlsplit(self.path)
                if url.path in STATIC:
                    file, mime = STATIC[url.path]
                    return self.respond(200, file.read_bytes(), mime)
                if url.path == "/snapshot.json":
                    return self.respond(200, body)
                if url.path == "/source":
                    query = parse_qs(url.query, max_num_fields=2)
                    side = query.get("side", ["head"])[0]
                    item = readers[side](query["id"][0])
                    if item:
                        return self.respond(200, encode(item))
            except (OSError, KeyError, ValueError):
                pass
            self.respond(404, encode({"error": "Исходник не доступен для этого снимка"}))

    return ThreadingHTTPServer(("127.0.0.1", port), Handler)


def serve(doc, repo=None, base=None, port=8318):
    if not 0 <= port <= 65535:
        raise ValueError("Порт должен быть в диапазоне от 0 до 65535")
    with server(doc, repo, base, port) as http:
        print(f"Atlas · http://127.0.0.1:{http.server_port}/  ·  Ctrl+C", flush=True)
        http.serve_forever()
