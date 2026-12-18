"""Exercise demo versions, languages, annotations, permissions and code filters on a real HTTP server."""

import argparse
from pathlib import Path
import secrets
from shutil import which
import subprocess
import sys
from tempfile import TemporaryDirectory
from urllib.parse import quote

from playwright.sync_api import expect, sync_playwright

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from tools.admin import Store
from tools.atlas import load
from tools.seed import sample
from browser_company import serve
from browser_journeys import (
    compare_assertions, compare_versions, filter_code, inspect_test_path, read_annotation, switch_language,
)


def add_working_branch(state):
    """Include languages outside the demo and change a bound file without touching its declaration."""
    checkout = state.home / "checkout"

    def git(*args):
        subprocess.run(["git", "-c", "core.hooksPath=/dev/null", *args], cwd=checkout, check=True)

    checkout.mkdir()
    git("clone", "--quiet", str(state.home / "samples/atlas.git"), ".")
    # Read the expected counts and source data from the actual demo releases.
    project = checkout / "examples/atlas"
    git("checkout", "--quiet", "--detach", "demo-v1.0")
    baseline = load(project)
    git("checkout", "--quiet", "main")
    current = load(project)
    tests = project / "tests.atlas"
    annotation = current["tests"]["qa_commit"]["annotation"]
    tests.write_text(tests.read_text().replace(annotation, "<b>текст</b> " + annotation, 1))
    files = project / "implementation.atlas"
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
    return baseline, current


def check(browser, url, width, screenshots, passwords, baseline, current, role="owner"):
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

    def navigate(hash_, branch="main"):
        page.goto(url + "?project=atlas&branch=" + quote(branch, safe="") + hash_)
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
        filter_code(page, navigate, shot, current)
        inspect_test_path(page, navigate, shot)
        compare_assertions(page, navigate)
        read_annotation(page, navigate, shot, current)
        switch_language(page, navigate, switch, shot, url, current)
        compare_versions(page, navigate, shot, baseline, current)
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
        sample(state, "atlas", "Сам Atlas", audit_demo=False)  # Exercise the original v1/v2 pair with an uncovered audit.
        baseline, current = add_working_branch(state)
        passwords = {role: secrets.token_urlsafe(20) for role in ("guest", "owner")}
        for role, password in passwords.items():
            state.account(role, password, role + "@example.invalid")
            state.grant(role, "atlas", role)
        state.admin("owner")
        with serve(state) as url:
            browser = pw.chromium.launch(executable_path=which("chromium"))
            for width in args.width:
                check(browser, url, width, args.screenshots, passwords, baseline, current)
                print("OK", width, flush=True)
            check(browser, url, 1280, args.screenshots, passwords, baseline, current, "guest")
            browser.close()
            print("OK · guest")
