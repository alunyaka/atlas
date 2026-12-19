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
        browser = pw.chromium.launch(executable_path=shutil.which("chromium"))
        page = browser.new_page(viewport={"width": 1440, "height": 900})
        errors = []
        page.on("pageerror", lambda exc: errors.append(str(exc)))
        page.set_default_timeout(5000)
        try:
            exercise(page, tmp, after, (verify_lens_navigation, verify_lens_comparison), before)
            nested_sources(Path(tmp))
            git("add", "src")
            git("commit", "-qm", "Nested packages with duplicate filenames")
            exercise(page, tmp, scan(tmp, cache=False), (verify_lens_hierarchy,))
            assert not errors, errors
        finally:
            browser.close()


def exercise(page, repo, snapshot, checks, base=None):
    with server(snapshot, repo, base) as http:
        thread = threading.Thread(target=http.serve_forever, daemon=True)
        thread.start()
        try:
            for check in checks:
                check(page, f"http://127.0.0.1:{http.server_port}/")
        finally:
            http.shutdown()
            thread.join()


def nested_sources(root):
    a, b = root / "src/a", root / "src/b"
    a.mkdir(parents=True)
    b.mkdir(parents=True)
    (root / "src/entry.py").write_text("from src.a.shared import submit\n\ndef order():\n    return submit()\n")
    for i in range(62):
        (a / f"part{i:02}.py").write_text(f"VALUE = {i}\n")
    (a / "shared.py").write_text("from src.b.shared import reserve\n\ndef submit():\n    return reserve()\n")
    (b / "shared.py").write_text("def reserve():\n    return 42\n")


def verify_lens_hierarchy(page, url):
    """Keep the caller's place across a cross-directory call and history traversal."""
    canvas = page.locator("#canvas")
    src = canvas.locator('[data-folder="src"]')
    folder = canvas.locator('[data-folder="src/a"]')
    files = canvas.locator('[data-node^="file:src/a/"]')
    target = canvas.locator('[data-node="file:src/a/shared.py"]')
    caller = canvas.locator('[data-node="py:src/a/shared.py::submit"]')
    callee = canvas.locator('[data-node="py:src/b/shared.py::reserve"]')
    focus = canvas.locator("#focus")
    press = page.keyboard.press

    page.goto(url)
    expect(folder).to_have_count(0)
    src.click()
    expect(folder).to_be_visible()
    expect(canvas.locator('[data-folder="src/b"]')).to_be_visible()
    expect(files).to_have_count(0)
    canvas.locator('[data-directory="."]:visible').first.click()
    rows = canvas.locator('[data-node^="file:"]')
    expect(rows).to_have_count(1)
    expect(rows).to_have_attribute("data-node", "file:src/entry.py")
    page.locator('#zoom [data-zoom="1"]').click()
    expect(rows).to_have_count(40)
    paths = rows.evaluate_all("items => items.map(e => e.dataset.node)")
    canvas.locator(".pager button").last.click()
    expect(rows).to_have_count(25)
    paths.extend(rows.evaluate_all("items => items.map(e => e.dataset.node)"))
    assert set(paths) == {"file:src/entry.py", "file:src/a/shared.py", "file:src/b/shared.py"} | {
        f"file:src/a/part{i:02}.py" for i in range(62)
    }
    page.locator('#zoom [data-zoom="2"]').click()
    expect(caller).to_be_visible()
    expect(callee).to_be_visible()
    expect(canvas.locator('[data-node="py:shop.py::basket"]')).to_have_count(0)
    press("Alt+ArrowLeft")
    expect(rows).to_have_count(25)
    page.locator('#zoom [data-zoom="0"]').click()
    folder.click()
    expect(files).to_have_count(40)
    expect(target).to_have_count(0)
    canvas.locator(".pager button").last.click()
    expect(files).to_have_count(23)
    target.focus()
    expect(target).to_be_in_viewport()
    scroll = canvas.evaluate("e => e.scrollTop")
    assert scroll > 0
    press("Enter")
    expect(caller).to_be_visible()
    expect(callee).to_have_count(0)
    caller.click()
    expect(focus).to_contain_text("src/a/shared.py")
    expect(callee).to_contain_text("вызывает")
    callee.click()
    expect(focus).to_contain_text("src/b/shared.py")
    expect(focus).to_contain_text("reserve")
    expect(caller).to_be_visible()
    press("Alt+ArrowLeft")
    expect(focus).to_contain_text("submit")
    press("Alt+ArrowRight")
    expect(focus).to_contain_text("reserve")
    press("Alt+ArrowLeft")
    press("Alt+ArrowLeft")
    expect(caller).to_be_visible()
    press("Alt+ArrowLeft")
    expect(files).to_have_count(23)
    expect(target).to_be_focused()
    assert abs(canvas.evaluate("e => e.scrollTop") - scroll) <= 1

    target.click()
    caller.click()
    expect(focus).to_contain_text("submit")
    page.reload()
    expect(focus).to_contain_text("src/a/shared.py")
    expect(callee).to_be_visible()
    press("Alt+ArrowUp")
    expect(caller).to_be_visible()
    expect(focus).to_have_count(0)
    press("Alt+ArrowUp")
    expect(files).to_have_count(40)
    press("Alt+ArrowUp")
    expect(folder).to_be_visible()
    page.locator('#heading [data-crumb=""]').click()
    expect(src).to_be_visible()

    page.set_viewport_size({"width": 390, "height": 844})
    src.click()
    folder.click()
    canvas.locator(".pager button").last.click()
    target.click()
    caller.click()
    expect(focus).to_contain_text("src/a/shared.py")
    expect(callee).to_be_visible()
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    page.locator('#heading [data-crumb="src/a"]').click()
    expect(files).to_have_count(40)
    page.locator('#heading [data-crumb="src"]').click()
    expect(folder).to_be_visible()


if __name__ == "__main__":
    main()
