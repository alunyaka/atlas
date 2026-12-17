"""Atlas without a runner. Requires Python, Git, Playwright and Chromium."""

import argparse
import secrets
import shutil
from pathlib import Path
from tempfile import TemporaryDirectory
from playwright.sync_api import sync_playwright, expect
from browser_company import serve, Store, sample, login, route, api
from tools.catalog import save_repo


def check(p, url, secret, out):
    def shot(name, w=1400, h=920):
        p.set_viewport_size({"width": w, "height": h})
        p.evaluate("document.fonts.ready")
        assert p.evaluate("document.documentElement.scrollWidth <= innerWidth"), name
        if out:
            p.screenshot(path=out / ("links-" + name + ".png"))

    login(p, url, "demo", secret)
    route(p, "#/test/timeout")
    anchor = p.locator(".marker-link")
    expect(anchor).to_be_visible()
    assert anchor.get_attribute("href").endswith("/examples/helpdesk/tests/test_flow.py#L42-L49")
    expect(p.locator(".run-summary")).to_have_count(0)
    expect(p.locator(".source")).to_contain_text("нет данных о запуске")
    shot("test")
    shot("mobile", 390, 844)
    p.click("[data-open-source='tests:timeout']")
    expect(p.locator(".source-code .highlight")).to_have_count(8)
    shot("snippet")
    p.keyboard.press("Escape")
    p.click("[data-action=account]")
    p.click('[href="?manage=projects"]')
    p.wait_for_selector(".config-item")
    shot("projects")
    p.click('[href="?manage=repositories"]')
    p.wait_for_selector('[href="?manage=repository&id=helpdesk"]')
    shot("repos")
    p.click('[href="?manage=repository&id=helpdesk"]')
    p.fill("[name=web]", "https://gitlab.example.org/team/support")
    p.select_option("[name=provider]", "gitlab")
    shot("repo")
    p.click("[value=save]")
    p.wait_for_selector(".config-item")
    p.click('[href="?manage=projects"]')
    p.click('[href="?manage=project&id=helpdesk"]')
    p.wait_for_selector("[name=analysis-paths]")
    expect(p.locator("[name=tests-paths]")).to_have_value("atlas/tests.atlas")
    shot("editproject")
    p.click(".config-cancel")
    p.click('[href="?manage=project"]')
    p.fill("[name=id]", "pilot")
    p.fill("[name=title]", "Поддержка сотрудников")
    p.fill("[name=analysis-paths]", "atlas/domain.atlas\natlas/requirements.atlas\natlas/scenarios.atlas")
    p.select_option("[name=code-repo]", "support-code")
    p.select_option("[name=tests-repo]", "support-qa")
    p.fill("[name=code-paths]", "atlas/implementation.atlas")
    p.fill("[name=tests-paths]", "atlas/missing.atlas")
    p.click("[value=check]")
    expect(p.locator(".config-feedback")).to_contain_text("missing.atlas")
    p.fill("[name=tests-paths]", "atlas/tests.atlas")
    p.click("[value=check]")
    expect(p.locator(".config-feedback")).to_contain_text("Пути проверены")
    shot("new")
    shot("small", 390, 884)
    p.click("[value=save]")
    p.wait_for_selector("main[data-route]")
    route(p, "#/test/timeout")
    assert "/-/blob/" in anchor.get_attribute("href") and anchor.get_attribute("href").endswith(
        "/tests/test_flow.py#L42-49"
    )
    expect(p.locator(".source")).to_contain_text("support-qa")
    expect(p.locator("button.project")).to_contain_text("Поддержка сотрудников")
    shot("split")
    p.goto(url + "?manage=project&id=pilot")
    p.fill("[name=title]", "Служба поддержки")
    p.click("[value=save]")
    p.wait_for_selector("main[data-route]")
    p.set_viewport_size({"width": 1440, "height": 946})
    p.click("[data-action=edit]")
    p.click("[data-action=create]")
    p.click('[data-file="support-qa/atlas/tests.atlas"]')
    p.select_option("[data-picker]", "test timeout")
    expect(p.locator("[name=marker-first]")).to_have_value("42")
    p.fill("[name=marker-last]", "41")
    p.wait_for_selector(".ed-invalid")
    p.fill("[name=marker-last]", "48")
    expect(p.locator(".ed-preview .marker-link")).to_contain_text("42–48")
    expect(p.locator(".ed-valid")).to_be_visible()
    shot("editor")
    p.click('[data-file="support-code/atlas/implementation.atlas"]')
    expect(p.locator(".ed-banner")).to_contain_text("support-qa")
    expect(p.locator(".ed-path")).to_contain_text("support-qa")
    p.click("[data-ed=hide]")
    shot("edmobile", 390, 844)
    p.set_viewport_size({"width": 1440, "height": 946})
    p.click("[data-ed=commit]")
    p.fill("input[name=message]", "Уточнить диапазон")
    with p.expect_response(api("workspace")) as opened:
        p.click("dialog[open] button.primary")
    payload = opened.value.json()
    assert payload["model"]["tests"]["timeout"]["marker"]["end"] == 48
    assert payload["source"]["layers"]["tests"]["sha"] in payload["source"]["references"]["timeout"]["url"]
    print("OK · runner-free markers, settings, project creation, edit, source lines and Git commit")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--screenshots", type=Path)
    args = parser.parse_args()
    with TemporaryDirectory() as folder:
        state = Store(Path(folder))
        sample(state, "helpdesk", "Внутренняя поддержка")
        sample(state, "marketplace", "Маркетплейс")
        for name in ("support-code", "support-qa"):
            origin = state.home / "samples" / (name + ".git")
            shutil.copytree(state.home / "samples/helpdesk.git", origin)
            save_repo(
                state,
                {
                    "id": name,
                    "provider": "gitlab",
                    "remote": str(origin),
                    "web": "https://gitlab.example.org/team/" + name,
                },
                local=True,
            )
        secret = secrets.token_urlsafe(24)
        state.account("demo", secret, "demo@example.invalid")
        state.grant("demo", "helpdesk", "owner")
        state.admin("demo")
        with serve(state) as url, sync_playwright() as pw:
            browser = pw.chromium.launch(executable_path=shutil.which("chromium"))
            p = browser.new_page()
            p.set_default_timeout(6200)
            errors = []
            p.on("pageerror", lambda e: errors.append(str(e)))
            try:
                check(p, url, secret, args.screenshots)
                assert not errors, errors
            except Exception:
                print(errors)
                if args.screenshots and not p.locator("input[type=password]").count():
                    p.screenshot(path=args.screenshots / "links-debug.png")
                raise
            finally:
                browser.close()


if __name__ == "__main__":
    main()
