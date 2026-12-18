"""Run from the root with python -B -m tests.browser_lens or python tests/browser_lens.py."""
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import threading

from playwright.sync_api import expect, sync_playwright

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tools.lens.changes import diff, impact
from tools.lens.core import scan
from tools.lens.viewer import server


def verify_lens_navigation(page, url):
    page.goto(url)
    page.locator("#search").fill("basket")
    page.locator('#canvas [data-node="py:shop.py::basket"]').first.click()
    expect(page.locator("#inspect")).to_contain_text("basket")
    expect(page.locator("#canvas")).to_contain_text("quantity")
    page.locator("[data-layer=packages]").click()
    expect(page.locator("#inspect")).to_contain_text("basket")
    page.locator("#inspect [data-source=head]").first.click()
    expect(page.locator("#source")).to_contain_text("return quantity()")
    page.keyboard.press("Escape")
    page.set_viewport_size({"width": 390, "height": 844})
    page.goto(url + "#node=py%3Ashop.py%3A%3Abasket")
    expect(page.locator("#canvas")).to_contain_text("quantity")
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    page.set_viewport_size({"width": 1440, "height": 900})


def verify_lens_comparison(page, url):
    page.goto(url)
    page.locator("[data-layer=changes]").click()
    expect(page.locator("#canvas")).to_contain_text("quantity")
    page.locator("[data-layer=impact]").click()
    expect(page.locator("#canvas")).to_contain_text("basket")
    page.goto(url + "#node=py%3Ashop.py%3A%3Aquantity")
    for side, value in (("base", "return 1"), ("head", "return 2")):
        page.locator(f"button[data-source={side}]:visible").first.click()
        expect(page.locator("#source")).to_contain_text(value)
        page.keyboard.press("Escape")


def main():
    with tempfile.TemporaryDirectory() as tmp, sync_playwright() as pw:
        def git(*args):
            subprocess.run(["git", "-c", "core.hooksPath=/dev/null", "-c", "user.name=Atlas",
                            "-c", "user.email=atlas@example.org", *args], cwd=tmp, check=True)
        git("init", "--template=", "-q")
        versions = []
        for number in [1, 2]:
            (Path(tmp) / "shop.py").write_text(
                f"def basket():\n    return quantity()\n\ndef quantity():\n    return {number}\n")
            git("add", "shop.py")
            git("commit", "-qm", "change")
            versions.append(scan(tmp, cache=False))
        before, after = versions
        after.update(diff=diff(before, after), impact=impact(before, after))
        with server(after, tmp, before) as http:
            thread = threading.Thread(target=http.serve_forever, daemon=True)
            thread.start()
            try:
                url = f"http://127.0.0.1:{http.server_port}/"
                browser = pw.chromium.launch(executable_path=shutil.which("chromium"))
                page = browser.new_page(viewport={"width": 1440, "height": 900})
                errors = []
                page.on("pageerror", lambda exc: errors.append(str(exc)))
                page.set_default_timeout(5000)
                verify_lens_navigation(page, url)
                verify_lens_comparison(page, url)
                assert not errors, errors
                browser.close()
            finally:
                http.shutdown()
                thread.join()


if __name__ == "__main__":
    main()
