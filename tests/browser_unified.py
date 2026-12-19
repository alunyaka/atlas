"""One Atlas session, two projections. Run python -B tests/browser_unified.py."""
import argparse
from contextlib import ExitStack
import json
from pathlib import Path
import secrets
from threading import Event
from unittest.mock import patch
from shutil import which
from tempfile import TemporaryDirectory
from urllib.parse import parse_qs, urlsplit

from playwright.sync_api import expect, sync_playwright

from browser_company import App, Store, api, sample, serve
from browser_explore import sign_in
from test_audit_api import git


def navigate(page, route):
    menu = page.locator('#top [data-action=menu]')
    if menu.is_visible():
        menu.click()
    page.locator(f'nav a[href="#/{route}"]').click()


def verify_project_map(page, pinned, shot):
    """Use the session and selected revision to inspect actual implementation lines."""
    with page.expect_response(api("lens")) as opened:
        navigate(page, "technical")
    revision = parse_qs(urlsplit(pinned).query)["revision"][0]
    assert opened.value.ok and opened.value.json()["revision"] == revision
    host = page.locator("#technical-map")
    expect(host.locator("#search")).to_be_visible()
    expect(host.locator("#inspect")).to_contain_text("Тесты по имени")
    shot("project")
    host.locator("#search").fill("commit")
    host.locator('[data-node="py:tools/repo.py::Repo::commit"]').first.click()
    expect(host.locator("#canvas")).to_contain_text("commit")
    assert "Repo%3A%3Acommit" in page.url
    page.reload()
    expect(host.locator("#canvas")).to_contain_text("commit")
    shot("method")
    with page.expect_response(api("file")) as fetched:
        host.locator('#canvas [data-source="head"]:visible, #inspect [data-source="head"]:visible').first.click()
    params = parse_qs(urlsplit(fetched.value.url).query)
    assert params["project"] == ["atlas"] and params["revision"] == [revision]
    expect(host.locator("#source")).to_contain_text("def commit(")
    shot("source")
    page.keyboard.press("Escape")
    navigate(page, "")
    expect(page.locator(".am-board")).to_be_visible()
    expect(host).to_have_count(0)


def verify_comparison(page, pinned, shot):
    page.goto(pinned + "#/technical")
    select = page.locator("#compare-base")
    expect(select).to_be_visible()
    sha = select.locator("option[value]:not([value=''])").last.get_attribute("value")
    with page.expect_response(lambda r: api("lens")(r) and "base=" in r.url) as reply:
        select.select_option(sha)
    assert reply.value.ok and reply.value.json()["base"] == sha
    host = page.locator("#technical-map")
    host.locator("#layer-picker").click()
    host.locator("[data-layer=changes]").click()
    assert "base=" + sha in page.url and "layer=changes" in page.url
    shot("comparison")


def verify_catalog_background(page, app, shot):
    """The first search stays open while a cold index catches up, including active filters."""
    with page.expect_response(api("catalog/v1/services")) as cold:
        navigate(page, "company")
    assert cold.value.json()["index"]["building"] == 3
    expect(page.locator("[data-cc-state=building]")).to_be_visible()
    field = page.locator("[data-cc-field=package]")
    field.fill("gunicorn")
    with page.expect_response(api("catalog/v1/services")):
        page.locator("[data-cc-search]").click()
    expect(page.locator("[data-cc-state=building]")).to_be_visible()
    shot("building")
    app.index.start()
    expect(page.locator("[data-cc-state]")).to_have_count(0, timeout=60000)
    expect(field).to_have_value("gunicorn")
    expect(page.locator("[data-cc-service]")).to_have_count(1)
    expect(page.locator('[data-cc-service="@atlas/code"]')).to_be_visible()
    # Simulate another project occupying the queue when the session notices
    # a real push. The very first head event must already mark the old SHA.
    release = Event()
    refresh = app.index.refresh

    def queued(pid):
        if not release.wait(45):
            raise TimeoutError("Catalog failed to surface the queued revision")
        refresh(pid)

    origin = app.state.home / "samples/atlas.git"
    old = git(origin, "rev-parse", "main")
    new = git(origin, "commit-tree", "main^{tree}", "-p", old, "-m", "New deployment")
    row = page.locator('[data-cc-service="@atlas/code"]')
    with patch.object(app.index, "refresh", queued):
        try:
            project = app.service("atlas")
            with project.lock:
                git(origin, "update-ref", "refs/heads/main", new, old)
                project.updated = 0
            # The normal workspace poll also runs on tab activation.
            page.evaluate("document.dispatchEvent(new Event('visibilitychange'))")
            expect(page.locator("[data-cc-state=updating]")).to_be_visible(timeout=30000)
            expect(page.locator("[data-cc-stale]").first).to_be_visible()
            expect(page.locator("[data-cc-oldest]").first).to_be_visible()
            expect(row.locator(".cc-origin")).to_contain_text(old[:8])
            shot("updating")
        finally:
            release.set()
    expect(row.locator(".cc-origin")).to_contain_text(new[:8], timeout=60000)
    expect(page.locator("[data-cc-stale]")).to_have_count(0)
    expect(field).to_have_value("gunicorn")
    shot("updated")
    with page.expect_response(api("catalog/v1/services")) as complete:
        page.locator("[data-cc-reset]").click()
    assert complete.value.json()["index"]["ready"] == 3
    expect(page.locator("[data-cc-service]")).to_have_count(3)


def verify_company_catalog(page, pinned, shot):
    """Search across projects, recheck permissions for export, and follow a pinned link."""
    page.goto(pinned + "#/")
    with page.expect_response(api("catalog/v1/services")) as response:
        navigate(page, "company")
    assert "project=" not in response.value.url
    row = page.locator('[data-cc-service="@atlas/code"]')
    expect(row).to_be_visible()
    expect(page.locator('[data-cc-service="@helpdesk/code"]')).to_be_visible()
    shot("directory")
    page.locator("[data-cc-field=package]").fill("gunicorn")
    with page.expect_response(api("catalog/v1/services")):
        page.locator("[data-cc-search]").click()
    expect(page.locator("[data-cc-service]")).to_have_count(1)
    row.locator("summary").click()
    expect(row).to_contain_text("23.0.0")
    shot("package")
    with page.expect_response(api("catalog/v1/services")), page.expect_download() as downloaded:
        page.locator("[data-cc-export]").click()
    data = json.loads(downloaded.value.path().read_bytes())
    assert len(data["items"]) == 1 and "projects" not in data
    found = data["items"][0]
    assert found["project"] == "atlas" and found["packages"][0]["name"] == "gunicorn"
    page.locator("[data-cc-map]").click()
    expect(page.locator(".cc-map #search")).to_be_visible()
    expect(page.locator(".cc-map [data-source]")).to_have_count(0)
    expect(page.locator(".cc-map #canvas")).to_contain_text("@atlas/code")
    expect(page.locator(".cc-map #inspect")).to_contain_text("Примеры тестов")
    shot("selection")
    page.locator("[data-cc-back]").click()
    expect(page.locator("[data-cc-field=package]")).to_have_value("gunicorn")
    page.locator("[data-cc-tab=packages]").click()
    package = page.locator('[data-cc-package="gunicorn"]')
    expect(package).to_be_visible()
    package.locator("summary").click()
    shot("versions")
    with page.expect_response(api("lens")) as opened:
        package.locator("[data-cc-open]").click()
    assert opened.value.json()["revision"] == found["projectRevision"]
    expect(page.locator("#technical-map #search")).to_be_visible()
    assert "revision=" + found["projectRevision"] in page.url
    page.go_back()
    expect(page.locator('[data-cc-package="gunicorn"]')).to_be_visible()
    page.locator("[data-cc-tab=services]").click()
    page.locator("[data-cc-reset]").click()
    with page.expect_response(api("lens")) as other:
        page.locator('[data-cc-open="@helpdesk/code"]').click()
    assert other.value.ok and "project=helpdesk" in other.value.url
    expect(page.locator("#technical-map #search")).to_be_visible()
    shot("helpdesk")


def verify_local_snapshot(page, pinned, shot):
    """A local import cannot enable a server file read, even for an existing path."""
    network = []
    page.on("request", lambda r: network.append(urlsplit(r.url).path))
    page.goto(pinned + "#/technical")
    expect(page.locator("#technical-message")).to_be_visible()
    shot("guest")
    payload = dict(schema="atlas-scan/1", mode="worktree", repo="preview", roots=["."],
                   analyzer="test", revision="a" * 40, partial=False, issues=[], profile="default",
                   nodes=[dict(kind="file", id="file:tools/repo.py", path="tools/repo.py", line=1,
                               end=1, name="repo.py", language="python", digest="b" * 64)], edges=[])
    page.locator("#open-snapshot").set_input_files({
        "name": "local.json", "mimeType": "application/json", "buffer": json.dumps(payload).encode()
    })
    host = page.locator("#technical-map")
    host.locator("#search").fill("repo.py")
    host.locator('[data-node="file:tools/repo.py"]').first.click()
    expect(host.locator("#canvas")).to_contain_text("repo.py")
    expect(host.locator("[data-source]")).to_have_count(0)
    assert "/api/lens" not in network and "/api/file" not in network and "repo.py" not in page.url
    shot("local")


def run(browser, work, widths, output):
    state = Store(work)
    projects = {"atlas": "Сам Atlas", "helpdesk": "Поддержка", "storefront": "Интернет-магазин"}
    for project, title in projects.items():
        sample(state, project, title)
    passwords = {role: secrets.token_urlsafe(24) for role in ("owner", "guest")}
    for role, password in passwords.items():
        state.account(role, password, role + "@example.invalid")
        for project in projects:
            state.grant(role, project, role)
    for width in widths:
        with ExitStack() as stack:
            with state.db() as db:
                db.execute("DELETE FROM catalog_index")
            app = App(state, secure=False)
            stack.callback(app.index.close)
            url = stack.enter_context(serve(state, app=app))
            for role, password in passwords.items():
                page = browser.new_page(viewport={"width": width, "height": 844 if width < 600 else 950})
                page.set_default_timeout(60000)
                errors = []
                page.on("pageerror", lambda exc: errors.append(str(exc)))

                def shot(label):
                    assert not errors, errors
                    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth + 1"), label
                    if output:
                        page.screenshot(path=output / f"{label}-{width}.png")

                try:
                    pinned = sign_in(page, url, role, password)
                    if role == "owner":
                        verify_catalog_background(page, app, shot)
                        page.goto(pinned + "#/")
                        expect(page.locator(".am-board")).to_be_visible()
                        verify_project_map(page, pinned, shot)
                        verify_comparison(page, pinned, shot)
                        verify_company_catalog(page, pinned, shot)
                    else:
                        verify_local_snapshot(page, pinned, shot)
                    print("OK", width, role, flush=True)
                except Exception:
                    if output:
                        page.screenshot(path=output / f"failure-{width}.png")
                    print(page.url, errors, flush=True)
                    raise
                finally:
                    page.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--screenshots", type=Path)
    parser.add_argument("--width", type=int, nargs="+", default=[1440, 390])
    args = parser.parse_args()
    if args.screenshots:
        args.screenshots.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory() as work, sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=which("chromium"))
        try:
            run(browser, Path(work), args.width, args.screenshots)
        finally:
            browser.close()
