"""Exercise source selection and publish using the actual downloaded client."""

import argparse
import os
import secrets
import shlex
import shutil
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

from playwright.sync_api import sync_playwright, expect
from browser_company import ROOT, Store, sample, serve, route, login


def run(page, url, password, out, work, mixed):
    def shot(name, width=1440, height=1010):
        page.set_viewport_size({"width": width, "height": height})
        page.evaluate("document.fonts.ready")
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth"), name
        assert not page.locator(".key-once").count()
        if out:
            page.screenshot(path=out / ("ci-" + name + ".png"))

    page.set_viewport_size({"width": 1440, "height": 1010})
    if mixed:
        login(page, url, "admin", password)
        page.goto(url + "?manage=projects")
    else:
        page.goto(url)
        page.fill("[name=name]", "admin")
        page.fill("[name=password]", password)
        page.click("form button")
    page.click('[href="?manage=project"]')
    page.fill("[name=id]", "support")
    page.fill("[name=title]", "Поддержка · " + ("Git и API" if mixed else "API"))
    paths = {
        "analysis": ["domain", "requirements", "scenarios"],
        "code": ["implementation"],
        "tests": ["tests"],
    }
    selected = []
    for k, names in paths.items():
        page.fill(f"[name={k}-paths]", "\n".join(f"atlas/{n}.atlas" for n in names))
        if k == "analysis" and mixed:
            continue
        selected.append(k)
        radio = page.locator(f"[name={k}-source][value=api]")
        if mixed:
            radio.check()
        expect(radio).to_be_checked()
        page.fill(f"[name={k}-id]", "support-" + k)
    page.click(".source-options summary")
    page.fill("[name=tests-web]", "https://gitlab.example.org/team/support")
    page.select_option("[name=tests-provider]", "gitlab")
    page.click(".source-options summary")
    page.click("[value=check]")
    expect(page.locator(".config-feedback")).to_contain_text("Ожидается публикация")
    if mixed:
        page.locator("main").evaluate("e => e.scrollTop=0")
        shot("mixed", 1440, 1140)
        page.locator('[data-layer-name="code"]').evaluate("e => e.scrollIntoView()")
        shot("middle", 1440, 820)
        page.set_viewport_size({"width": 390, "height": 844})
        page.locator('[data-layer-name="code"]').evaluate("e => e.scrollIntoView()")
        shot("mobile", 390, 844)
        page.set_viewport_size({"width": 1440, "height": 1010})
    page.click("[value=save]")
    page.wait_for_selector(".publish-card")
    if mixed:
        expect(page.locator(".git-status")).to_contain_text("проверено")
        shot("waiting")
        shot("small", 390, 844)
        page.set_viewport_size({"width": 1440, "height": 1010})
    assert page.locator(".api-card").count() == len(selected)
    pending = page.context.new_page()
    pending.goto(url + "?project=support")
    expect(pending.locator(".waiting-label")).to_be_visible()
    for k in reversed(selected):
        card = page.locator("#" + k)
        card.locator("summary").click()
        expect(card.locator(".key-row")).to_be_visible()
        if k == "tests":
            if mixed:
                card.evaluate("e=>e.scrollIntoView()")
                shot("setup")
                page.set_viewport_size({"width": 390, "height": 844})
                card.evaluate("e=>e.scrollIntoView()")
                shot("setup-mobile", 390, 844)
                page.set_viewport_size({"width": 1440, "height": 1010})
            with page.expect_download() as downloaded:
                card.locator(".download-publisher").click()
            downloaded.value.save_as(work / "publish.py")
            assert (work / "publish.py").read_bytes() == (ROOT / "tools/publish.py").read_bytes()
        cmd = card.locator(".copy-field code").first.text_content()
        args = shlex.split(cmd.replace("\\\n", ""))
        assert args[0:2] == ["python3", "publish.py"]
        card.locator("[data-key=issue]").click()
        token = card.locator(".key-once code").text_content()
        assert len(token) > 30 and token not in cmd
        card.locator("[data-key=hide]").click()
        assert not page.locator(".key-once").count()
        env = {
            "PATH": os.environ["PATH"],
            "ATLAS_LAYER_TOKEN": token,
            "CI_COMMIT_SHA": "d" * 40,
            "CI_COMMIT_REF_NAME": "main",
            "CI_PIPELINE_ID": "37",
        }
        result = subprocess.run(
            [sys.executable, *args[1:]],
            cwd=work,
            env=env,
            check=False,
            text=True,
            capture_output=True,
            timeout=20,
        )
        assert not result.returncode, result.stderr
        assert token not in result.stdout + result.stderr
        card.locator("summary").click()
        page.click(".refresh-status")
        expect(card.locator(".received")).to_be_visible()
    if mixed:
        shot("published")
        shot("published-mobile", 390, 844)
    expect(pending.locator(".node").first).to_be_visible(timeout=16000)
    pending.close()
    page.set_viewport_size({"width": 1440, "height": 1010})
    page.click(".config-row .primary")
    page.wait_for_selector("main[data-route]")
    route(page, "#/test/timeout")
    expect(page.locator("details[data-step]")).to_have_count(6)
    assert (
        page.locator(".marker-link")
        .get_attribute("href")
        .endswith("/-/blob/" + "d" * 40 + "/tests/test_flow.py#L42-49")
    )
    if not mixed:
        expect(page.locator("[data-action=edit]")).to_have_count(0)
        shot("test")
        shot("test-mobile", 390, 844)
    else:
        page.click("[data-action=branches]")
        expect(page.locator("dialog[open]")).to_contain_text("API")
        shot("versions")
        page.keyboard.press("Escape")
        page.click("[data-action=edit]")
        page.click("[data-action=create]")
        expect(page.locator(".ed-api")).to_have_count(2)
        expect(page.locator("[data-file]")).to_have_count(3)
        shot("editor")
        page.goto(url + "?manage=project&id=support")
        expect(page.locator("[name=tests-source][value=api]")).to_be_checked()
        expect(page.locator("[name=tests-web]")).to_have_value("https://gitlab.example.org/team/support")
        page.locator("[data-layer-name=tests]").evaluate("e=>e.scrollIntoView()")
        shot("edit", 1440, 960)
        page.locator("[name=code-source][value=git]").check()
        page.click("[value=save]")
        expect(page.locator(".api-card")).to_have_count(1)
        expect(page.locator(".api-card .received")).to_be_visible()
    print("OK · mixed Git / API" if mixed else "OK · API without Git")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--screenshots", type=Path)
    args = parser.parse_args()
    with sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=shutil.which("chromium"))
        for mixed in (True, False):
            with TemporaryDirectory() as folder:
                state = Store(Path(folder))
                if mixed:
                    sample(state, "helpdesk", "Поддержка")
                work = Path(folder) / "build"
                shutil.copytree(ROOT / "examples/helpdesk/atlas", work / "atlas")
                password = secrets.token_urlsafe(24)
                state.account("admin", password, "a@example.org")
                state.admin("admin")
                if mixed:
                    state.grant("admin", "helpdesk", "owner")
                with serve(state) as url:
                    page = browser.new_context().new_page()
                    page.set_default_timeout(6200)
                    errors = []
                    page.on("pageerror", lambda e: errors.append(str(e)))
                    try:
                        run(page, url, password, args.screenshots, work, mixed)
                        assert not errors, errors
                    except Exception:
                        print(errors)
                        if args.screenshots and not page.locator("input[type=password],.key-once").count():
                            page.screenshot(path=args.screenshots / "ci-debug.png")
                        raise
                    finally:
                        page.context.close()
        browser.close()


if __name__ == "__main__":
    main()
