"""Локальный просмотр проекта. Запуск — python -m tools.web examples/marketplace"""

import argparse
import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote

from .atlas import load


WEB_DIR = Path(__file__).resolve().parents[1] / "web"
TYPES = {
    ".html": "text/html; charset=utf-8",
    ".js": "text/javascript; charset=utf-8",
    ".mjs": "text/javascript; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".woff2": "font/woff2",
    ".woff": "font/woff",
    ".ttf": "font/ttf",
    ".svg": "image/svg+xml",
    ".ico": "image/x-icon",
    ".png": "image/png",
    ".webp": "image/webp",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
}


def static_file(url):
    """Возвращает только ресурсы интерфейса. Каталог проекта не раздаётся."""
    if url == "/":
        url = "/index.html"
    if not url.startswith("/") or WEB_DIR.is_symlink():
        return None
    path = WEB_DIR
    for part in url[1:].split("/"):
        if not part or part.startswith(".") or any(c in part for c in "\\:\0"):
            return None
        path /= part
        if path.is_symlink():
            return None
    suffix = path.suffix.lower()
    if suffix not in TYPES or (suffix == ".html" and url != "/index.html"):
        return None
    if path.is_file():
        return TYPES[suffix], path.read_bytes()


class Handler(BaseHTTPRequestHandler):
    def respond(self, status, content_type, body):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        cache = "private, max-age=3600" if content_type == "image/svg+xml" else "no-store"
        self.send_header("Cache-Control", cache)
        self.send_header("X-Content-Type-Options", "nosniff")
        if status == 405:
            self.send_header("Allow", "GET, HEAD")
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def json(self, status, data):
        body = json.dumps(data, ensure_ascii=False).encode("utf-8", "backslashreplace")
        self.respond(status, "application/json; charset=utf-8", body)

    def do_GET(self):
        url = self.path.partition("?")[0]
        if url == "/api/session":
            return self.json(200, {"local": True})
        if url == "/api/model":
            try:
                model = load(self.server.project)
            except (ValueError, OSError) as exc:
                return self.json(422, {"error": str(exc)})
            return self.json(200, model)
        if url == "/api/source":
            return self.json(200, self.server.source)
        try:
            resource = static_file(unquote(url, errors="strict"))
        except (OSError, ValueError):
            resource = None
        if resource is None:
            return self.respond(404, "text/plain", b"Not found")
        self.respond(200, *resource)

    do_HEAD = do_GET

    def do_POST(self):
        self.respond(405, "text/plain", b"Read only")

    do_PUT = do_PATCH = do_DELETE = do_POST


class AtlasServer(ThreadingHTTPServer):
    def __init__(self, address, project, branch=None, revision=None):
        self.project = project
        self.source = {"branch": branch, "revision": revision}
        super().__init__(address, Handler)


def main():
    parser = argparse.ArgumentParser(description="Локальный просмотр модели Atlas без редактирования")
    parser.add_argument("project", type=Path, help="каталог проекта")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=3000)
    parser.add_argument("--branch")
    parser.add_argument("--revision")
    args = parser.parse_args()
    address = (args.host, args.port)
    with AtlasServer(address, args.project, args.branch, args.revision) as server:
        print(f"Atlas · http://{args.host}:{server.server_port}/", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()
