"""Exercise demo versions, languages, annotations, permissions and code filters on a real HTTP server."""

import argparse
from pathlib import Path
import secrets
from shutil import which
import subprocess
import sys
from tempfile import TemporaryDirectory

from playwright.sync_api import expect, sync_playwright

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from tools.admin import Store
from tools.seed import sample
from browser_company import serve


def add_working_branch(state):
    """Include languages outside the demo and change a bound file without touching its declaration."""
    checkout = state.home / "checkout"

    def git(*args):
        subprocess.run(["git", "-c", "core.hooksPath=/dev/null", *args], cwd=checkout, check=True)

    checkout.mkdir()
    git("clone", "--quiet", str(state.home / "samples/atlas.git"), ".")
    files = checkout / "examples/atlas/implementation.atlas"
    extra = ["web/lib.cpp", "web/api.cs", "web/theme.scss"]
    declarations = "".join(f'  file "{name}"\n' for name in extra)
    files.write_text(
        files.read_text().replace('  file "web/editor.css"', declarations + '  file "web/editor.css"')
    )
    for path in extra:
        (checkout / path).touch()
    css = checkout / "web/workspace.css"
    css.write_text("/* modified in branch */\n" + css.read_text())
    git("add", ".")
    git("-c", "user.name=Atlas", "-c", "user.email=demo@example.org", "commit", "-qm", "Branch files")
    git("push", "--quiet", "origin", "HEAD:refs/heads/atlas/feature")


def check(browser, url, width, screenshots, passwords, role="owner"):
    page = browser.new_page(viewport={"width": width, "height": 900}, reduced_motion="reduce")
    page.set_default_timeout(6000)
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    find = page.locator

    def shot(name):
        assert not errors, errors
        assert find("main").evaluate("el=>el.scrollWidth<=el.clientWidth+1"), name
        if width >= 1024 and name in ("overview", "trace"):
            assert find(".am-field").evaluate(
                "el=>el.scrollWidth<=el.clientWidth+2 && el.scrollHeight<=el.clientHeight+2"
            ), name
        if name == "changes":
            assert find(".cm-plot").evaluate(
                """el=>{
              const {left,right,top}=el.getBoundingClientRect()
              const controls=el.querySelector('.g-controls').getBoundingClientRect()
              return [...el.querySelectorAll('.g-card,.g-tag')].every(node=>{
                const r=node.getBoundingClientRect()
                return r.left>=left && r.right<=right && r.top>=top && r.bottom<=controls.top
              })
            }"""
            )
        if screenshots:
            page.screenshot(path=screenshots / f"atlas-{width}-{name}.png")

    def navigate(hash_):
        page.goto(url + "?project=atlas&branch=main" + hash_)
        expect(find("main")).to_have_attribute("data-route", hash_.split("?")[0])

    def switch(lang):
        with page.expect_navigation():
            find("select[data-language]").select_option(lang)
        expect(find("html")).to_have_attribute("lang", lang)

    try:
        page.goto(url + "?project=atlas")
        if role == "guest":
            switch("en")
            expect(find("h1")).to_have_text("Sign in to Atlas")
            find("input[name=name]").fill("invalid")
            find("input[name=password]").fill("invalid")
            find("form button").click()
            expect(find("[role=alert]")).not_to_be_empty()
            assert not any("а" <= s.lower() <= "я" for s in find("[role=alert]").inner_text())
        find("input[name=name]").fill(role)
        find("input[name=password]").fill(passwords[role])
        find("input[name=password]").press("Enter")
        expect(find(".am-board")).to_be_visible()
        if role == "guest":
            expect(find("[data-code-filter]")).to_have_count(0)
            navigate("#/compare")
            expect(find(".cm-summary")).to_contain_text("Only layers")
            expect(find(".cm-test-totals")).to_have_count(0)
            expect(find("main")).not_to_contain_text("tools/service.py")
            assert not errors, errors
            return
        shot("overview")
        find("[data-code-filter]").click()
        find('input[name=ext][value=".css"]').check()
        expect(find(".cf-results li")).to_have_count(2)
        expect(find(".cf-results")).not_to_contain_text(".js")
        shot("filter")
        find("[data-code-node=Editor]").click()
        expect(find(".am-info")).to_contain_text("web/editor.css")
        expect(find(".am-info [data-open-source]")).to_have_count(2)
        expect(find('[data-code-path="web/editor.js"]')).to_have_attribute("data-code-match", "no")
        find("[data-code-filter]").click()
        find(".cf-results [data-open-source]").first.click()
        expect(find(".source-code")).to_be_visible()
        expect(find("dialog")).to_contain_text(".css")
        page.keyboard.press("Escape")
        find("[data-code-filter]").click()
        find("[data-cf-reset]").click()
        find("[name=language][value=Python]").check()
        expect(find(".cf-results li")).to_have_count(4)
        find("[data-cf-reset]").click()
        page.keyboard.press("Escape")
        navigate("#/summary")
        expect(find(".cf-summary")).to_contain_text("Python")
        expect(find(".cf-summary")).to_contain_text("50")
        shot("summary")
        navigate("#/architecture?test=qa_commit&zoom=3")
        expect(find(".am-tracing")).to_be_visible()
        expect(find(".am-details")).to_contain_text("Права тестировщика")
        if width >= 1024:
            for number in ("1.1", "1.2", "2.1", "3.1", "3.2", "4.1", "5.1", "6.1", "6.2", "7.1"):
                expect(find(".am-wires")).to_contain_text(number)
        shot("trace")
        test_note = find(".am-tests [data-annotation]").first
        expect(find(".annotation-popover")).to_have_count(0)
        test_note.click()
        expect(find(".annotation-popover")).to_contain_text("WSGI")
        assert "test_company.py#L380-L395" in find(".annotation-popover a").get_attribute("href")
        shot("note")
        test_note.click()
        expect(find(".annotation-popover")).to_have_count(0)
        find("[data-action=account]").click()
        shot("account")
        switch("en")
        expect(find(".am-tracing")).to_be_visible()
        expect(find(".am-heading")).to_contain_text("Product map")
        expect(find(".am-board")).to_have_attribute("data-level", "3")
        expect(find(".am-roots")).to_contain_text("Участник")
        shot("english")
        page.reload()
        expect(find(".am-heading")).to_contain_text("Product map")
        navigate("#/requirement/qa_branch")
        find("main [data-annotation]").first.click()
        expect(find(".annotation-popover")).to_be_visible()
        page.keyboard.press("Escape")
        page.goto(url + "?manage=projects")
        expect(find("main h1")).to_have_text("Manage projects")
        shot("settings")
        switch("ru")
        expect(find("main h1")).to_have_text("Управление проектами")
        navigate("#/compare")
        expect(find(".cm-test-totals strong")).to_have_text("6 → 7")
        expect(find(".cm-gaps")).to_contain_text("1 → 1")
        expect(find(".cm-plot .g-card[data-op=added]")).to_have_count(2)
        shot("diff")
        find("[data-only]").check()
        expect(find(".cm-plot .g-tag[data-op=added]").first).to_be_visible()
        shot("changes")
        find(".cm-group button").filter(has_text="report_by_sha").click()
        expect(find(".cm-object")).to_contain_text("Добавлено")
        find(".cm-values [data-file-ref]").click()
        expect(find(".source-code .highlight").first).to_be_visible()
        page.keyboard.press("Escape")
        find("[data-back]").click()
        find("[data-swap]").click()
        expect(find(".cm-test-totals strong")).to_have_text("7 → 6")
        expect(find(".g-card[data-op=removed]")).to_have_count(2)
        shot("removed")
        find('[data-pick="rightBranch"]').select_option("atlas/demo/baseline")
        expect(find(".cm-test-totals strong")).to_have_text("7 → 6")
        find('[data-pick="rightBranch"]').select_option("main")
        expect(find(".cm-test-totals strong")).to_have_text("7 → 7")
        for side, tag in (("left", "demo-v1.0"), ("right", "demo-v2.0")):
            select = find(f'[data-pick="{side}Revision"]')
            value = select.locator("option").filter(has_text=tag).first.get_attribute("value")
            select.select_option(value)
            expect(find(".cm-test-totals strong")).to_have_text("6 → 7")
        page.reload()
        expect(find(".cm-test-totals strong")).to_have_text("6 → 7")
        find("[data-map-kind=modules]").click()
        expect(find(".g-card[data-op=added]")).to_contain_text("Результаты тестов")
        if width >= 1280:
            find('[data-pick="rightBranch"]').select_option("atlas/feature")
            find(".cm-group button").filter(has_text="web/workspace.css").click()
            expect(find(".cm-values [data-file-ref]")).to_have_count(2)
            for index in (0, 1):
                find(".cm-values [data-file-ref]").nth(index).click()
                expect(find(".source-code")).to_be_visible()
                assert ("modified in branch" in find(".source-code").inner_text()) == bool(index)
                page.keyboard.press("Escape")
            page.goto(url + "?project=atlas&branch=atlas%2Ffeature#/")
            find("[data-code-filter]").click()
            for category, name, path in (
                ("language", "C++", "lib.cpp"),
                ("language", "C#", "api.cs"),
                ("ext", ".scss", "theme.scss"),
            ):
                find(f'input[name={category}][value="{name}"]').check()
                expect(find(".cf-results li")).to_have_count(1)
                expect(find(".cf-results li")).to_contain_text(path)
                find("[data-cf-reset]").click()
        assert not errors, errors
    except Exception:
        if screenshots:
            page.screenshot(path=screenshots / f"atlas-{width}-failure.png")
        print("Browser errors", errors)
        raise
    finally:
        page.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--screenshots", type=Path)
    parser.add_argument("--width", type=int, nargs="+", default=[1440, 1024, 390])
    args = parser.parse_args()
    with TemporaryDirectory() as work, sync_playwright() as pw:
        state = Store(Path(work))
        sample(state, "atlas", "Сам Atlas")
        add_working_branch(state)
        passwords = {role: secrets.token_urlsafe(20) for role in ("guest", "owner")}
        for role, password in passwords.items():
            state.account(role, password, role + "@example.invalid")
            state.grant(role, "atlas", role)
        state.admin("owner")
        with serve(state) as url:
            browser = pw.chromium.launch(executable_path=which("chromium"))
            for width in args.width:
                check(browser, url, width, args.screenshots, passwords)
                print("OK", width, flush=True)
            check(browser, url, 1280, args.screenshots, passwords, "guest")
            browser.close()
            print("OK · guest")
