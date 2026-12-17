"""Проверка карты магазина в Chromium. Запуск — python tests/browser_architecture.py"""

import argparse
import itertools
import secrets
from pathlib import Path
from shutil import which
import sys
from threading import Thread
from tempfile import TemporaryDirectory

from playwright.sync_api import expect, sync_playwright

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from tools.web import AtlasServer, Handler
from tools.admin import Store
from tools.seed import sample
from browser_company import api, serve


def verify(browser, url, width, screenshots):
    page = browser.new_page(
        viewport={"width": width, "height": 800 if width <= 1280 else 970},
        has_touch=width <= 450, reduced_motion="reduce",
    )
    page.set_default_timeout(4000)
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.goto(url)
    page.evaluate("document.fonts.ready")
    find = page.locator

    def check(name):
        assert not errors, errors
        assert find("main").evaluate("m=>m.scrollWidth <= m.clientWidth")
        if width >= 1024:
            assert find("main").evaluate("m=>m.scrollHeight <= m.clientHeight")
            assert find(".am-field").evaluate("m=>m.scrollWidth <= m.clientWidth + 1")
        if screenshots:
            page.screenshot(path=screenshots / f"shop-{width}-{name}.png")

    expect(find(".am-board")).to_be_visible()
    check("overview")
    assert find(".am-board [data-node]:visible").count() == 3
    for level in range(1, 4):
        find('[data-zoom="1"]').click()
        check(level)
        if level == 1:
            expect(find('[data-node="Catalog"]')).to_be_visible()
            expect(find('[data-node="Basket"]')).not_to_be_visible()
        if level == 2:
            expect(find('[data-node="Basket"]')).to_be_visible()
            expect(find(".am-methods").last).not_to_be_visible()
    find('[data-step="put"]').click()
    check("add")
    expect(find(".am-details .am-code")).to_contain_text("INSERT market.korzina")
    expect(find(".am-details .am-code")).not_to_contain_text("SELECT")
    find('[data-test="add_to_korzina"]').click()
    check("test")
    expect(find(".am-checks .am-hit")).to_have_count(2)
    expect(find(".am-wire.am-on")).to_have_count(5)
    if width >= 1024:
        expect(find(".am-wire-label")).to_have_count(4)
        expect(find(".am-wire-label b")).to_have_text(["1.1", "1.2", "2.1", "2.2"])
    for level in [0, 1, 2, 3]:
        find(f'[data-level="{level}"]').click()
        expect(find('[data-test][aria-pressed="true"]')).to_be_visible()
    page.reload()
    expect(find('[data-test][aria-pressed="true"]')).to_be_visible()
    expect(find('.am-board[data-level="3"]')).to_be_visible()
    before = find(".am-roots").evaluate(
        "r=>[...r.children].map(c=>[c.offsetLeft,c.offsetTop,c.offsetWidth,c.offsetHeight])"
    )
    for flags in itertools.product((False, True), repeat=3):
        for key, enabled in zip(("scenarios", "code", "tests"), flags):
            find(f'[data-overlay="{key}"]').set_checked(enabled)
        assert find(".am-action").first.is_visible() == flags[0]
        assert find(".am-method").first.is_visible() == flags[1]
        assert find(".am-details [data-test]").first.is_visible() == flags[2]
        assert before == find(".am-roots").evaluate(
            "r=>[...r.children].map(c=>[c.offsetLeft,c.offsetTop,c.offsetWidth,c.offsetHeight])"
        )
    expect(find('[data-test][aria-pressed="true"]')).to_be_visible()
    find('.am-details [data-case="sold_out"]').click()
    expect(find(".am-checks .am-warning")).to_have_text(["Без теста", "Без теста"])
    check("gap")
    find("[data-scenario]").select_option("shopping")
    find('[data-node="Catalog"]').click()
    expect(find(".am-info")).to_contain_text("backend/goods.java")
    find("[data-close]").click()
    if width >= 1024:
        find("[data-panel]").click()
        expect(find(".am-inspector")).not_to_be_visible()
        find("[data-panel]").click()
        find("[data-fit]").click()
        page.keyboard.press("+")
        expect(find(".am-board")).to_have_attribute("data-level", "1")
        find('[data-node="Web"]').dblclick()
        expect(find(".am-local")).to_be_visible()
        expect(find('.am-local [data-local-depth="1"]')).to_be_visible()
        page.keyboard.press("Escape")
        expect(find(".am-local")).to_be_hidden()
        expect(find(".am-board")).to_have_attribute("data-level", "1")
        expect(find(".am-info")).to_be_hidden()
        page.keyboard.press("f")
        expect(find(".am-board")).to_have_attribute("data-level", "0")
        find('nav [data-id="sold_out"]').click()
        expect(find("[data-scenario]")).to_have_value("sold_out")
        expect(find(".am-board")).to_have_attribute("data-level", "0")
        find('[data-group="tests"]').click()
        expect(find('nav [data-id="sold_out"]')).to_be_visible()
        find("nav a.tests").click()
        expect(find(".am-tracing")).to_be_visible()
    page.goto(url + "#/test/add_to_korzina")
    find(".arch-back").click()
    expect(find(".am-wire.am-on")).to_have_count(5)
    assert not errors, errors
    page.close()
    print("OK", width, flush=True)


def verify_editor(browser, screenshots):
    with TemporaryDirectory() as work:
        state = Store(Path(work))
        sample(state, "storefront", "Интернет-магазин")
        with serve(state) as url:
            for role in ("guest", "owner"):
                password = secrets.token_urlsafe(18)
                state.account(role, password, role + "@example.invalid")
                state.grant(role, "storefront", role)
                page = browser.new_page(viewport={"width": 1440, "height": 900})
                page.set_default_timeout(6000)
                errors = []
                page.on("pageerror", lambda e: errors.append(str(e)))
                find = page.locator
                page.goto(url)
                find("input[name=name]").fill(role)
                find("input[name=password]").fill(password)
                find("input[name=password]").press("Enter")
                expect(find(".am-board")).to_be_visible()
                if role == "guest":
                    expect(find("[data-overlay]")).to_have_count(1)
                    expect(find(".am-page")).not_to_contain_text("goods.java")
                    expect(find(".am-page")).not_to_contain_text("test_add_to_korzina")
                    assert not errors, errors
                    page.close()
                    continue
                if screenshots:
                    page.screenshot(path=screenshots / "shop-owner-overview.png")
                find('[data-zoom="1"]').click()
                expect(find(".am-field")).to_be_visible()
                expect(find(".am-board")).to_have_attribute("data-level", "1")
                find('[data-test="add_to_korzina"]').click()
                expect(find(".am-board")).to_have_attribute("data-level", "3")
                expect(find(".am-zoom input")).to_have_value("3")
                assert find(".marker-link").get_attribute("href").endswith("#L35-L74")
                if screenshots:
                    page.screenshot(path=screenshots / "shop-owner-test.png")
                find("[data-action=edit]").click()
                find("[data-action=create]").click()
                expect(find(".ed-branch")).to_be_visible()
                for file, declaration, field, value in (
                    ("architecture", "component Catalog", "Название", "Каталог магазина"),
                    ("implementation", "artifact Store", "Технология", "React 19"),
                    ("implementation", "implement Cart.add", "Вызов · submit", "POST /basket"),
                    ("shopping", "scenario shopping", "Группа", "Заказы / Корзина"),
                    ("tests", "test add_to_korzina", "Группа", "Корзина / API"),
                    ("tests", "test add_to_korzina", "Текст аннотации", "Проверка <корзины>"),
                    ("tests", "test add_to_korzina", "Ссылка (HTTP или HTTPS)", "https://example.org/QA-1"),
                ):
                    find(f'[data-file="{file}.atlas"]').click()
                    find("[data-picker]").select_option(declaration)
                    if field in ("Текст аннотации", "Ссылка (HTTP или HTTPS)"):
                        if find(".ed-annotation:not([open])").count():
                            find(".ed-annotation summary").click()
                    with page.expect_response(api("validate")):
                        find(".ed-body").get_by_label(field, exact=True).fill(value)
                    expect(find("[data-ed=commit]")).to_be_enabled()
                if screenshots:
                    page.screenshot(path=screenshots / "shop-owner-editor.png")
                find("[data-ed=commit]").click()
                find("dialog input[name=message]").fill("Уточнить название, вызов и группы")
                find("dialog button.primary").click()
                expect(find(".am-board")).to_be_visible()
                find('[data-level="3"]').click()
                expect(find(".am-zoom input")).to_have_value("3")
                expect(find(".am-roots")).to_contain_text("Каталог магазина")
                expect(find(".am-roots")).to_contain_text("React 19")
                expect(find(".am-details")).to_contain_text("POST /basket")
                find(".am-tests [data-annotation]").first.click()
                expect(find(".annotation-popover")).to_contain_text("Проверка <корзины>")
                expect(find(".annotation-popover a")).to_have_attribute("href", "https://example.org/QA-1")
                assert not errors, errors
                page.close()
        print("OK · roles, zoom, source, editor and commit")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--screenshots", type=Path)
    parser.add_argument("--width", type=int, nargs="+", default=[1440, 1024, 390, 320])
    args = parser.parse_args()
    Handler.log_message = lambda *args: None
    with AtlasServer(("127.0.0.1", 0), ROOT / "examples/storefront") as server, sync_playwright() as pw:
        Thread(target=server.serve_forever, daemon=True).start()
        browser = pw.chromium.launch(executable_path=which("chromium"))
        verify_editor(browser, args.screenshots)
        for width in args.width:
            verify(browser, f"http://127.0.0.1:{server.server_port}/", width, args.screenshots)
        browser.close()
        server.shutdown()
