"""Проверка UI маркетплейса. Запуск — python tests/browser_smoke.py http://127.0.0.1:3000"""

import argparse
from shutil import which

from playwright.sync_api import expect, sync_playwright


def check_test(page, scenario, test):
    steps = page.locator("main [data-step]").evaluate_all("els => els.map(e => e.dataset.step)")
    assert steps == [step["id"] for step in scenario["steps"]], (page.url, steps)
    checks = page.locator("main [data-check]").evaluate_all(
        "els => els.map(e => [e.dataset.check, e.dataset.covered])"
    )
    expected = [[name, str(name in test["covers"]).lower()] for name in scenario["expects"]]
    assert sorted(checks) == sorted(expected), (page.url, checks, expected)


def check_viewport(browser, url, width):
    page = browser.new_page(viewport={"width": width, "height": 900})
    page.set_default_timeout(5000)
    errors = []
    page.on("pageerror", lambda error: errors.append(str(error)))

    def ready(route):
        expect(page).to_have_url(url + route)
        expect(page.locator("main")).to_have_attribute("data-route", route)
        page.evaluate("document.fonts.ready")
        overflow = page.evaluate("document.documentElement.scrollWidth - innerWidth")
        assert overflow <= 0, (route, width, f"переполнение на {overflow} px")
        assert not errors, (route, width, errors)

    model = page.request.get(url + "api/model", fail_on_status_code=True).json()
    page.goto(url + "#/")
    ready("#/")
    expect(page.locator("main .node")).to_have_count(len(model["modules"]))
    if width == 390:
        page.locator("[data-action=menu]").click()
    page.locator("[data-group=tests]").click()
    for key in model["tests"]:
        expect(page.locator(f'a[href="#/test/{key}"]:visible').first).to_be_visible()
    page.locator('a[href="#/test/late_money"]:visible').first.click()
    for key in sorted(model["tests"], key=lambda k: k != "late_money"):
        route = f"#/test/{key}"
        if key != "late_money":
            page.goto(url + route)
        ready(route)
        test = model["tests"][key]
        check_test(page, model["scenarios"][test["scenario"]], test)

    for route in ["#/scenario/split_delivery", "#/module/Order", "#/gaps"]:
        page.goto(url + route)
        ready(route)
    page.close()
    print(f"OK · {width}px · {len(model['tests'])} автотестов")


def check_navigation(browser, url):
    page = browser.new_page(viewport={"width": 1280, "height": 800})
    page.set_default_timeout(5000)
    page.goto(url)
    expect(page.locator(".mini")).to_be_hidden()
    page.locator('[data-action="plus"]').click()
    expect(page.locator('#amount')).to_have_text("115%")
    page.locator('[data-action="fit"]').click()
    expect(page.locator('#amount')).to_have_text("100%")
    page.locator('[data-wire="Order/Refund"]').click()
    expect(page.locator("dialog")).to_contain_text("RefundRequested")
    page.locator('dialog a[href="#/scenario/late_duplicate"]').click()
    page.locator('.checks a[href="#/test/late_money"]').click()
    page.locator('.path-strip > div:first-child [data-via="duplicate"]').click()
    expect(page.locator("#step-duplicate .inside")).to_contain_text("billing.check_idempotency")

    page.keyboard.press("/")
    page.locator("#query").fill("PAY-91")
    page.locator('nav a[href="#/module/Refund/reject"]').click()
    expect(page.locator("#edge-reject .inside")).to_contain_text("refunds.check_limit")
    page.locator("#edge-reject a.item-link").click()
    expect(page.locator("#step-reject .inside")).to_be_visible()
    page.locator("#step-reject .receiver").click()
    expect(page.locator("#edge-decline .inside")).to_contain_text("Нет привязки")
    page.locator(".coverage").click()
    expect(page.locator(".gap")).to_have_count(4)
    page.locator('.brand a').click()
    page.locator(".overview-link").click()
    expect(page.locator(".metric")).to_have_count(3)
    expect(page.locator(".summary-list").first.locator("a")).to_have_count(7)
    expect(page.locator("#runs a")).to_have_count(7)
    page.locator(".summary-list").first.locator("a").first.click()
    expect(page.locator(".selected-check")).to_be_visible()
    page.locator(".brand a").click()
    page.locator('[data-action="layers"]').click()
    page.locator('[data-layer="labels"]').uncheck()
    expect(page.locator('.wire-name:visible')).to_have_count(0)
    page.keyboard.press("Escape")
    page.locator('.switch a[href="#/list"]').click()
    expect(page.locator("a.list-row")).to_have_count(5)
    page.close()
    print("OK · карта, связи, маршрут, поиск, обработчик, пробелы, слои и список")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("url", nargs="?", default="http://127.0.0.1:3000")
    base = parser.parse_args().url.rstrip("/") + "/"
    chromium = which("chromium") or which("chromium-browser") or which("google-chrome")
    with sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=chromium)
        for width in (1440, 390):
            check_viewport(browser, base, width)
        check_navigation(browser, base)
        browser.close()
