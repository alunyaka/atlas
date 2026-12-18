"""Run with python tests/browser_plugins.py. Local HTTPS Atlas and a synthetic external identity page."""

from contextlib import contextmanager
import html
import json
import os
from pathlib import Path
import secrets
import shutil
import ssl
import subprocess
from tempfile import TemporaryDirectory
import threading
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit
from wsgiref.simple_server import make_server

from playwright.sync_api import expect, sync_playwright

from browser_company import App, LocalServer, QuietHandler, Store


ATLAS_PLUGIN_API = 1


class Login:
    def begin(self, relay):
        return "https://identity.example.org/signin?state=" + relay, "request"

    def verify(self, fields, request_id):
        if fields["proof"] != request_id:
            raise ValueError
        return "stable"


def register(api, settings):
    api.auth(Login())


@contextmanager
def server(root, entries):
    pem = root / "https.pem"
    subprocess.run(["openssl", "req", "-x509", "-nodes", "-newkey", "rsa:2048", "-days", "1",
                    "-subj", "/CN=localhost", "-keyout", pem, "-out", pem], check=True, stderr=subprocess.DEVNULL)
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.load_cert_chain(pem)
    config = root / "providers.json"
    config.write_text(json.dumps({"version": 1, "plugins": entries}))
    store = Store(root / "data")
    store.account("member", secrets.token_urlsafe(20), "member@example.org")
    with patch.dict(os.environ, ATLAS_PLUGINS_FILE=str(config)):
        app = App(store)
    with make_server("127.0.0.1", 0, app, server_class=LocalServer, handler_class=QuietHandler) as srv:
        srv.socket = ctx.wrap_socket(srv.socket, server_side=True)
        thread = threading.Thread(target=srv.serve_forever, kwargs={"poll_interval": 0.05})
        thread.start()
        try:
            yield f"https://127.0.0.1:{srv.server_port}/"
        finally:
            srv.shutdown()
            thread.join()


def verify_plugin_login(page, origin, shot):
    # A real cross-site top-level POST exercises the browser's SameSite policy.
    def identity(route):
        state = html.escape(parse_qs(urlsplit(route.request.url).query)["state"][0])
        route.fulfill(content_type="text/html", body=f"""
            <form method="post" action="{origin}auth/work/callback">
              <input type="hidden" name="RelayState" value="{state}">
              <button name="proof" value="invalid">Cancel</button>
              <button name="proof" value="request">Accept</button>
            </form>""")

    page.route("https://identity.example.org/**", identity)
    destination = origin + "?project=desk#/summary"
    page.goto(destination)
    choose = page.get_by_role("button", name="Войти через Active Directory", exact=True)
    expect(choose).to_be_visible()
    expect(page.locator("input[name=password]")).to_be_visible()
    expect(page.locator("#login-options button")).to_have_count(2)
    shot("choice")
    choose.click()
    page.get_by_text("Cancel").click()
    expect(page.locator("#login-options [aria-live]")).to_contain_text("Попробуйте ещё раз")
    shot("error")
    page.goto(destination)
    page.locator("select[data-language]").select_option("en")
    choose = page.get_by_role("button", name="Sign in with Active Directory", exact=True)
    expect(choose).to_be_visible()
    shot("english")
    choose.click()
    page.get_by_text("Accept").click()
    expect(page).to_have_url(destination)
    expect(page.locator("#leave")).to_be_visible()
    session = page.request.get(origin + "api/session").json()
    assert session["user"] == "member" and session["projects"] == [] and not session["administrator"]


def main():
    output = os.environ.get("ATLAS_SHOTS")
    first = dict(id="work", label="Active Directory", module=__name__, users={"stable": "member"}, settings={})
    second = dict(first, id="partner", label="Корпоративная учётная запись партнёра")
    with TemporaryDirectory() as tmp, server(Path(tmp), [first, second]) as url, sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=shutil.which("chromium"))
        try:
            for width, height in ((1500, 940), (390, 844)):
                page = browser.new_page(ignore_https_errors=True, viewport={"width": width, "height": height})

                def shot(name):
                    assert page.locator(".signin").evaluate("e => e.scrollWidth <= e.clientWidth + 1")
                    if output:
                        page.screenshot(path=Path(output) / f"login-{width}-{name}.png", full_page=True)

                verify_plugin_login(page, url, shot)
                page.close()
                print("OK", width)
        finally:
            browser.close()


if __name__ == "__main__":
    main()
