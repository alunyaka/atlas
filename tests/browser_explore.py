"""Local zoom, projection context and permissions. Run with python tests/browser_explore.py."""

import argparse
from contextlib import contextmanager
from pathlib import Path
import secrets
from shutil import copytree, which
import subprocess
import sys
from tempfile import TemporaryDirectory
from threading import Thread
from urllib.parse import parse_qs, urlsplit

from playwright.sync_api import expect, sync_playwright

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from browser_company import api, serve
from tools.admin import Store
from tools.atlas import load
from tools.seed import sample
from tools.web import AtlasServer, Handler


def settled(page):
    """Wait for fonts and layout, including scroll restoration on the next animation frame."""
    page.evaluate("document.fonts.ready")
    page.evaluate("new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(() => resolve())))")


def camera(view):
    return view.evaluate("el => [el.scrollLeft, el.scrollTop, el.scrollWidth, el.scrollHeight]")


def select_view(page, view):
    page.locator(f'[data-view="{view}"]').click()
    expect(page.locator(".am-page")).to_have_attribute("data-projection", view)
    settled(page)


def verify_local(page, url, shot):
    """Open the server from the overview by mouse and keyboard, all the way to a pinned file."""
    find = page.locator
    page.goto(url + "#/architecture?scenario=save_tests&zoom=0")
    server = find('[data-node="Server"]')
    local = find(".am-local")
    service = local.locator('[data-local-node="Api"]')
    for keyboard in (False, True):
        expect(find('.am-board[data-level="0"]')).to_be_visible()
        if keyboard:
            server.press("Enter")
        else:
            server.dblclick()
        expect(local.locator('[data-local-depth="1"]')).to_be_visible()
        expect(service).to_be_visible()
        expect(local.locator('[data-neighbor="Clients"]').first).to_be_visible()
        expect(local.locator('[data-neighbor="Git"]').first).to_be_visible()
        expect(local.locator('[data-local-node="Editor"], [data-local-node="Origin"]')).to_have_count(0)
        if not keyboard:
            shot("server")
        if keyboard:
            service.press("Enter")
        else:
            service.click()
        expect(local.locator('[data-local-depth="2"]')).to_be_visible()
        if keyboard:
            page.keyboard.press("+")
        else:
            local.locator('[data-local-zoom="1"]').click()
        expect(local.locator('[data-local-depth="3"]')).to_be_visible()
        expect(local.locator('[data-neighbor="Clients"]:visible').first).to_contain_text("Вход")
        expect(local.locator('[data-neighbor="Git"]:visible').first).to_contain_text("Выход")
        method = local.locator('[data-local-method="Branch.save"]').first
        expect(method).to_contain_text("Repo.commit")
        expect(method).to_have_attribute("data-open-source", "code:Branch.save")
        if not keyboard:
            shot("calls")
        if keyboard:
            method.press("Enter")
        else:
            method.click()
        expect(find("dialog[open]")).to_contain_text("tools/repo.py")
        expect(find(".source-code .highlight").first).to_contain_text("def commit(")
        if not keyboard:
            shot("file")
        page.keyboard.press("Escape")
        expect(find("dialog[open]")).to_have_count(0)
        expect(local).to_be_visible()
        if keyboard:
            local.locator("[data-local-exit]").press("Enter")
        else:
            local.locator("[data-local-exit]").click()
        expect(local).to_be_hidden()
        expect(find('.am-board[data-level="0"]')).to_be_visible()
    server.hover()
    page.mouse.wheel(0, -100)
    expect(service).to_be_visible()
    find("[data-local-back]").click()
    expect(find('.am-board[data-level="0"]')).to_be_visible()


def verify_projections(page, url, shot, repository):
    """Follow a specific occurrence of Branch.save, including a test and the pinned revision."""
    find = page.locator
    page.goto(url + "#/architecture?scenario=save_tests&zoom=3")
    details = find(".am-details")
    step = details.locator('[data-step="save"]')
    test = details.locator('[data-test="qa_commit"]')
    view = find(".am-projection")
    revision = parse_qs(urlsplit(url).query)["revision"][0]

    def context(projection):
        expect(find(".am-page")).to_have_attribute("data-projection", projection)
        expect(details.locator("[data-scenario]")).to_have_value("save_tests")
        expect(step).to_have_attribute("aria-pressed", "true")
        expect(test).to_have_attribute("aria-pressed", "true")
        expect(find("[data-action=branches] code")).to_have_text(revision[:8])
        assert parse_qs(urlsplit(page.url).query)["revision"] == [revision]
        params = parse_qs(urlsplit(page.url).fragment.partition("?")[2])
        assert params["test"] == ["qa_commit"] and params["step"] == ["save"], params
        if projection != "architecture":
            expect(view.locator('[data-p-step="save"][aria-pressed=true]').first).to_be_visible()

    test.click()
    step.click()
    context("architecture")
    settled(page)
    original = camera(find(".am-field"))
    select_view(page, "functions")
    context("functions")
    expect(view.locator('[data-p-rule="qa_branch"]').first).to_contain_text("Права тестировщика")
    shot("functions")
    select_view(page, "scenarios")
    context("scenarios")
    expect(view.locator('[data-p-step="save"]').first).to_contain_text("Создать коммит")
    shot("scenarios")
    select_view(page, "code")
    context("code")
    expect(view).to_contain_text("Repo.commit")
    expect(view).to_contain_text("tools/repo.py")
    shot("code")
    view.locator('[data-open-source="code:Branch.save"]').first.click()
    expect(find("dialog[open]")).to_contain_text("tools/repo.py")
    page.keyboard.press("Escape")
    find('[data-projection-zoom="1"]').click()
    settled(page)
    view.evaluate("el => el.scrollTo(el.scrollWidth, el.scrollHeight)")
    settled(page)
    code_camera = camera(view)
    select_view(page, "tests")
    context("tests")
    expect(view.locator('[data-p-check="audit"][data-p-status="missing"]')).to_contain_text("Без теста")
    shot("tests")
    view.locator('[data-open-source="tests:qa_commit"]').first.click()
    expect(find(".source-code .highlight").first).to_contain_text("def test_qa_can_only_commit_tests")
    page.keyboard.press("Escape")
    select_view(page, "architecture")
    context("architecture")
    expect(find(".am-board")).to_have_attribute("data-level", "3")
    assert camera(find(".am-field")) == original
    select_view(page, "code")
    assert camera(view) == code_camera
    page.reload()
    context("code")
    expect(view).to_contain_text("Repo.commit")
    select_view(page, "architecture")
    find("[data-overlay=code]").uncheck()
    select_view(page, "functions")
    expect(find("[data-overlay=code]")).not_to_be_checked()
    select_view(page, "code")
    expect(view).not_to_contain_text("Repo.commit")
    expect(view.locator("[data-open-source]")).to_have_count(0)
    expect(find("[data-overlay=code]")).not_to_be_checked()
    shot("hidden")
    find("[data-enable-layer=code]").click()
    context("code")
    expect(find("[data-overlay=code]")).to_be_checked()
    expect(view).to_contain_text("Repo.commit")
    select_view(page, "architecture")
    test.click()
    details.locator('[data-step=""]').click()
    step.click()
    test.click()
    context("architecture")

    # Follow the same feature in Atlas's own model and check the exact Git blob.
    page.goto(url + "#/architecture?view=code&scenario=follow_step&step=source")
    with page.expect_response(api("file")) as opened:
        view.locator('[data-open-source="code:Projection.code"]').click()
    assert opened.value.ok
    query = parse_qs(urlsplit(opened.value.url).query)
    assert query["revision"] == [revision] and query["ref"] == ["code:Projection.code"]
    path = "web/projections.js"
    expected = subprocess.check_output(["git", "show", f"{revision}:{path}"], cwd=repository, timeout=10)
    assert opened.value.json() == {"path": path, "text": expected.decode("utf-8")}
    expect(find("dialog[open] p code")).to_have_text(path)
    expect(find("dialog[open] p")).to_contain_text(revision[:8])
    expect(find(".source-code .highlight")).to_contain_text("function codeMap(")
    shot("javascript")
    page.keyboard.press("Escape")


def verify_restricted(page, url, shot):
    """Open deliberately shared owner URLs in a separate guest browser context."""
    find = page.locator
    for view in ("code", "tests"):
        page.goto("about:blank")
        with page.expect_response(api("workspace")) as opened:
            page.goto(url + f"#/architecture?view={view}&scenario=save_tests&test=qa_commit&step=save&zoom=3")
        assert opened.value.ok
        data = opened.value.json()
        assert not any(data["model"][key] for key in ("implements", "artifacts", "tests"))
        assert not data["source"].get("sources") and not data["source"].get("references")
        expect(find(".am-page [data-view=functions]")).to_be_visible()
        params = parse_qs(urlsplit(page.url).fragment.partition("?")[2])
        assert not ({"code", "tests"} & set(params.get("view", []))) and "test" not in params
        for layer in ("code", "tests"):
            expect(find(f"[data-view={layer}], [data-overlay={layer}], [data-enable-layer={layer}]")).to_have_count(0)
        expect(find("main [data-open-source], main [data-test], main [data-code-path]")).to_have_count(0)
        for text in ("Repo.commit", "tools/repo.py", "test_company.py"):
            expect(find(".am-page")).not_to_contain_text(text)
        shot("guest-" + view)


def verify_gap(page, url, shot):
    find = page.locator
    page.goto(url + "#/architecture?scenario=sold_out&step=refuse&view=code")
    view = find(".am-projection")
    expect(view.locator("[data-p-gap=source]").first).to_contain_text("Исходник не привязан")
    expect(find(".am-details")).to_contain_text("Исходник не привязан")
    expect(view.locator('[data-open-source="code:Cart.unavailable"]')).to_have_count(0)
    expect(view.locator('[data-p-step="refuse"][aria-pressed=true]').first).to_be_visible()
    shot("no-file")
    select_view(page, "tests")
    expect(view.locator("[data-p-gap=tests]").first).to_contain_text("Нет связанных тестов")
    expect(view.locator("[data-p-check][data-p-status=missing]")).to_have_count(2)
    for check in ("unchanged", "warning"):
        expect(view.locator(f"[data-p-check={check}]")).to_contain_text("Без теста")
    shot("no-tests")
    select_view(page, "scenarios")
    expect(find(".am-details [data-scenario]")).to_have_value("sold_out")
    expect(view.locator('[data-p-step="refuse"][aria-pressed=true]').first).to_be_visible()


def verify_large(page, url, shot, project):
    """Add a hundredth neighbour without reshuffling the original map."""
    find = page.locator
    page.goto(url + "#/architecture?scenario=save_tests&zoom=0")
    local = find(".am-local")
    viewport = local.locator(".lm-viewport")
    mini = local.locator("[data-minimap]")
    positions = []
    for count in (100, 101):
        if count == 101:
            append_services(project, 100, 100)
            page.reload()
        services = [c for c in load(project)["components"].values()
                    if c.get("parent") == "Server" and c["kind"] == "service"]
        assert len(services) == count
        find("[data-node=Server]").dblclick()
        expect(mini.locator("[data-viewport]")).to_be_visible()
        expect(local.locator("[data-local-node=Api]")).to_be_visible()
        settled(page)
        assert 0 < local.locator("[data-local-node]").count() < count
        positions.append(local.locator("[data-local-node]").evaluate_all(
            "els => Object.fromEntries(els.map(e => [e.dataset.localNode, [e.offsetLeft, e.offsetTop]]))"
        ))
        target = local.locator("[data-local-node=Service098]")
        expect(target).to_have_count(0)
        thumb = mini.locator("[data-mini-node=Service098]").bounding_box()
        assert thumb
        page.mouse.click(thumb["x"] + thumb["width"] / 2, thumb["y"] + thumb["height"] / 2)
        expect(target).to_be_in_viewport()
        settled(page)
        moved = camera(viewport)
        assert moved[1] > 0
        if count == 100:
            shot("large")
            select_view(page, "functions")
            select_view(page, "architecture")
            expect(target).to_be_in_viewport()
            assert camera(viewport) == moved
        target.click()
        expect(local.locator('[data-local-depth="2"]')).to_be_visible()
        local.locator("[data-local-exit]").click()
        expect(find(".am-field")).to_be_visible()
    assert len(positions[0]) > 1 and positions[0] == positions[1], positions


def verify_route_layout(page, url, shot):
    """Check deep links before any user interaction can scroll a clipped selection into view."""
    find = page.locator
    width = page.viewport_size["width"]
    route = url + "#/architecture?scenario=save_tests&test=qa_commit&step=save&zoom=0"
    revision = parse_qs(urlsplit(url).query)["revision"][0]
    step = find('.am-details [data-step="save"][aria-pressed=true]')

    def selection():
        expect(step.locator("b")).to_have_text("6")
        expect(find('.am-details [data-test="qa_commit"]')).to_have_attribute("aria-pressed", "true")
        expect(find("[data-action=branches] code")).to_have_text(revision[:8])
        assert parse_qs(urlsplit(page.url).query)["revision"] == [revision]
        if width >= 1024:
            settled(page)
            expect(step).to_be_in_viewport()
            pinned = find(".am-pinned").bounding_box()
            inspector = find(".am-inspector").bounding_box()
            box = step.bounding_box()
            assert box["y"] >= pinned["y"] + pinned["height"] - 1, (box, pinned)
            assert box["y"] + box["height"] <= inspector["y"] + inspector["height"] + 1, (box, inspector)

    page.goto(route)
    expect(find('.am-board[data-level="0"]')).to_be_visible()
    selection()
    shot("route")
    view = find(".am-projection")
    for name in ("functions", "scenarios", "code", "tests"):
        select_view(page, name)
        selection()
        expect(find(".am-projection-tools output")).to_have_text("100%")
        if width <= 390:
            content, available = view.evaluate("el => [el.scrollWidth, el.clientWidth]")
            assert content <= available + 1, (name, content, available)
        if name == "scenarios":
            chain = view.locator(".ap-chain")
            for number, key, status in (("5", "denied", "403"), ("7", "retry", "409")):
                row = chain.locator(f'[data-p-step="{key}"]')
                expect(row.locator(".ap-number")).to_have_text(number)
                expect(row).to_contain_text(status)
        if name == "tests":
            expect(view.locator(".ap-no-run")).to_have_text("Нет данных о запуске")
            expect(view.locator(".ap-summary")).to_contain_text("По модели · 4 из 5")
            audit = view.locator("[data-p-check=audit][data-p-status=missing]")
            expect(audit).to_contain_text("Без теста")
            expect(audit.locator(".ap-copy")).to_have_text(
                "В журнале проекта есть одна запись о коммите с именем тестировщика и новой версией."
            )

    page.goto(route + "&local=Api&depth=3")
    current = find('.am-local [data-local-depth="3"] .lm-list .lm-entry.lm-current')
    method = current.locator('[data-local-method="Branch.save"]')
    expect(method).to_contain_text("Repo.commit")
    expect(current.locator('[data-local-step="save"][aria-pressed=true]')).to_have_text("6")
    selection()
    settled(page)
    bounds = find(".am-local .lm-list").bounding_box()
    box = method.bounding_box()
    assert box["y"] >= bounds["y"] - 1, (box, bounds)
    assert box["y"] + box["height"] <= bounds["y"] + bounds["height"] + 1, (box, bounds)
    shot("active-call")


def append_services(project, first, last):
    with (project / "architecture.atlas").open("a", encoding="utf-8") as file:
        for index in range(first, last + 1):
            name = f"Service{index:03d}"
            file.write(f'\ncomponent {name} "{name}" {{ kind service parent Server }}\n')


@contextmanager
def local_server(project):
    with AtlasServer(("127.0.0.1", 0), project) as server:
        thread = Thread(target=server.serve_forever, kwargs={"poll_interval": 0.05})
        thread.start()
        try:
            yield f"http://127.0.0.1:{server.server_port}/"
        finally:
            server.shutdown()
            thread.join()


@contextmanager
def session(browser, width, screenshots, label):
    page = browser.new_page(viewport={"width": width, "height": 800 if width <= 1280 else 900},
                            reduced_motion="reduce")
    page.set_default_timeout(6000)
    errors = []
    page.on("pageerror", lambda error: errors.append(str(error)))

    def shot(name):
        settled(page)
        assert not errors, errors
        assert page.locator("main").evaluate("el => el.scrollWidth <= el.clientWidth + 1"), name
        if screenshots:
            page.screenshot(path=screenshots / f"explore-{width}-{name}.png")

    try:
        yield page, shot
        assert not errors, errors
    except Exception:
        if screenshots:
            page.screenshot(path=screenshots / f"explore-{width}-{label}-failure.png")
        print(label, page.url, errors, flush=True)
        raise
    finally:
        page.close()


def sign_in(page, url, role, password):
    project = url + "?project=atlas&branch=main"
    page.goto(project)
    page.locator("input[name=name]").fill(role)
    page.locator("input[name=password]").fill(password)
    with page.expect_response(api("workspace")) as opened:
        page.locator("input[name=password]").press("Enter")
    assert opened.value.ok
    expect(page.locator(".am-board")).to_be_visible()
    return project + "&revision=" + opened.value.json()["source"]["revision"]


def run(browser, work, widths, screenshots):
    state = Store(work)
    sample(state, "atlas", "Сам Atlas", audit_demo=False)  # Exercise the original v1/v2 pair with an uncovered audit.
    passwords = {role: secrets.token_urlsafe(20) for role in ("guest", "owner")}
    for role, password in passwords.items():
        state.account(role, password, role + "@example.invalid")
        state.grant(role, "atlas", role)
    Handler.log_message = lambda *args: None
    with serve(state) as url, local_server(ROOT / "examples/storefront") as shop:
        for width in widths:
            with session(browser, width, screenshots, "owner") as (page, shot):
                pinned = sign_in(page, url, "owner", passwords["owner"])
                verify_local(page, pinned, shot)
                verify_projections(page, pinned, shot, work / "samples/atlas.git")
                verify_route_layout(page, pinned, shot)
            with session(browser, width, screenshots, "guest") as (page, shot):
                pinned = sign_in(page, url, "guest", passwords["guest"])
                verify_restricted(page, pinned, shot)
            with session(browser, width, screenshots, "storefront") as (page, shot):
                verify_gap(page, shop, shot)
            project = copytree(ROOT / "examples/atlas", work / f"large-{width}")
            present = sum(c.get("parent") == "Server" and c["kind"] == "service"
                          for c in load(project)["components"].values())
            append_services(project, present, 99)
            with local_server(project) as large, session(browser, width, screenshots, "large") as (page, shot):
                verify_large(page, large, shot, project)
            print("OK", width, flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--screenshots", type=Path)
    parser.add_argument("--width", type=int, nargs="+", default=[1440, 1280])
    args = parser.parse_args()
    with TemporaryDirectory() as work, sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=which("chromium"))
        try:
            run(browser, Path(work), args.width, args.screenshots)
        finally:
            browser.close()
