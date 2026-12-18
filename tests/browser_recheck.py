"""Compare two local Helpdesk revisions and follow recommendations to their exact snapshots."""

import argparse
from pathlib import Path
import secrets
from shutil import which
from tempfile import TemporaryDirectory
from urllib.parse import parse_qs, urlencode, urlsplit

from playwright.sync_api import expect, sync_playwright

from browser_canvas import git
from browser_company import Store, api, login, sample, serve
from browser_explore import session, settled


ENTRY = '[data-review="recheck"]'
SLA = "atlas/review/sla"
MISSING = "atlas/review/no-tests"
PREVIOUS = "atlas/review/reassigned"
CHECK = "sla_boundary.on_time"


def revisions(work):
    """Build branches only inside the disposable sample repository."""
    repo = work / "checkout"
    git(work, "clone", "-q", "--no-local", "samples/helpdesk.git", "checkout")

    def commit(branch):
        git(repo, "commit", "-qam", "Update the sample SLA")
        git(repo, "push", "-q", "origin", "HEAD:refs/heads/" + branch)
        return git(repo, "rev-parse", "HEAD").strip()

    refs = {"main": git(repo, "rev-parse", "HEAD").strip()}
    for filename, match in (
        ("domain", ("transition escalate ",)), ("requirements", ("30",)),
        ("scenarios", ("expect on_time", "scenario sla_boundary", "Таймер сообщает")),
    ):
        path = repo / "atlas" / (filename + ".atlas")
        rows = path.read_text(encoding="utf-8").splitlines(keepends=True)
        path.write_text("".join(line.replace("30", "45") if any(s in line for s in match) else line
                                for line in rows), encoding="utf-8")
    refs[SLA] = commit(SLA)
    tests = repo / "atlas/tests.atlas"
    tests.write_text(tests.read_text(encoding="utf-8").replace("covers before, on_time", "covers before"), encoding="utf-8")
    refs[PREVIOUS] = commit(PREVIOUS)
    tests.unlink()
    refs[MISSING] = commit(MISSING)
    return refs


def compare(page, refs, target):
    params = {"leftBranch": "main", "leftRevision": refs["main"], "rightBranch": target, "rightRevision": refs[target]}
    with page.expect_response(api("compare")) as compared:
        page.goto(page.url.partition("#")[0] + "#/compare?" + urlencode(params))
    assert compared.value.ok
    expect(page.locator(ENTRY)).to_be_visible()
    return compared.value.json()


def open_list(page, count):
    entry = page.locator(ENTRY)
    expect(entry.locator("[data-rc-count]")).to_have_text(str(count))
    entry.press("Enter")
    back = page.locator("[data-rc-close]")
    expect(back).to_be_focused()
    expect(back).to_be_in_viewport()
    return page.locator(".rc-panel")


def destination(link, branch, revision, route):
    with link.page.context.expect_page() as opened:
        link.click()
    target = opened.value
    try:
        expect(target.locator("main")).to_have_attribute("data-route", route)
        assert parse_qs(urlsplit(target.url).query) == {
            "project": ["helpdesk"], "branch": [branch], "revision": [revision],
        }
        check = target.locator("[data-check=on_time]")
        expect(check).to_contain_text("45" if branch == SLA else "30")
        if route.startswith("#/scenario"):
            expect(check).to_have_class("selected-check")
        else:
            expect(check).to_have_attribute("data-covered", "true")
    finally:
        target.close()


def verify_recheck(page, refs, shot):
    """Inspect a rule, transition and expectation. No test has changed between these versions."""
    snapshot = compare(page, refs, SLA)
    assert snapshot["left"]["model"]["tests"] == snapshot["right"]["model"]["tests"]
    page.locator(ENTRY).scroll_into_view_if_needed()
    shot("recheck-summary")
    panel = open_list(page, 3)
    expect(panel).to_contain_text("Рекомендация не меняет покрытие и результат запуска")
    expect(panel.locator("[data-rc-reason][open]")).to_have_count(1)
    shot("recheck")
    for ref, field in (("deadline", "text"), ("Work.escalate", "when"), (CHECK, "text")):
        row = panel.locator(f'[data-rc-reason="{ref}"]')
        if row.get_attribute("open") is None:
            row.locator("summary").click()
        diff = row.locator(f'[data-rc-field="{field}"]')
        expect(diff.locator("span").first.locator("mark").first).to_have_text("30")
        expect(diff.locator("span").last.locator("mark").first).to_have_text("45")
        expect(row.locator("[data-rc-test=timeout]").first).to_be_visible()
    expect(row.locator("[data-rc-test]")).to_have_count(1)
    source = row.locator("[data-rc-source]")
    row.scroll_into_view_if_needed()
    settled(page)
    shot("recheck-expectation")
    source.focus()
    top = page.locator(".cm-aside").evaluate("el => el.scrollTop")
    source.press("Enter")
    expect(page.locator(".cm-object")).to_contain_text("sla_boundary")
    expect(page.locator(".cm-values").first.locator(".cm-highlight").filter(has_text="on_time")).to_contain_text("30")
    expect(page.locator(".cm-values").last.locator(".cm-highlight").filter(has_text="on_time")).to_contain_text("45")
    page.locator("[data-rc-return]").press("Enter")
    expect(source).to_be_focused()
    expect(row.locator(".rc-reason")).to_be_visible()
    assert abs(page.locator(".cm-aside").evaluate("el => el.scrollTop") - top) <= 1
    destination(row.locator("[data-rc-check]"), SLA, refs[SLA], "#/scenario/sla_boundary/check/on_time")
    destination(row.locator("[data-rc-test]"), SLA, refs[SLA], "#/test/timeout")
    panel.locator("[data-rc-close]").click()
    expect(page.locator(ENTRY)).to_be_focused()
    page.locator("[data-swap]").click()
    panel = open_list(page, 3)
    row = panel.locator(f'[data-rc-reason="{CHECK}"]')
    if row.get_attribute("open") is None:
        row.locator("summary").click()
    expect(row.locator(".rc-diff span").first).to_contain_text("45")
    expect(row.locator(".rc-diff span").last).to_contain_text("30")
    destination(row.locator("[data-rc-test]"), "main", refs["main"], "#/test/timeout")
    row.scroll_into_view_if_needed()
    shot("recheck-reverse")
    page.evaluate("localStorage.setItem('atlas.interface.language', 'en')")
    page.reload()
    panel = open_list(page, 3)
    expect(panel.locator("h2")).to_have_text("Recheck after changes")
    expect(panel.locator(".rc-diff mark").first).to_have_text("45")
    shot("recheck-english")
    page.evaluate("localStorage.removeItem('atlas.interface.language')")
    page.reload()
    expect(page.locator(ENTRY)).to_contain_text("Перепроверить после изменения")


def verify_previous(page, refs, shot):
    compare(page, refs, PREVIOUS)
    panel = open_list(page, 3)
    row = panel.locator(f'[data-rc-reason="{CHECK}"]')
    if row.get_attribute("open") is None:
        row.locator("summary").click()
    current = row.locator("[data-rc-side=right]")
    expect(current).to_contain_text("Без теста")
    expect(current.locator("[data-rc-test]")).to_have_count(0)
    old = row.locator("[data-rc-side=left]")
    expect(old).to_contain_text("Только в версии «Было»")
    destination(old.locator("[data-rc-test]"), "main", refs["main"], "#/test/timeout")
    row.scroll_into_view_if_needed()
    shot("recheck-previous")


def verify_limited(page, refs, branch, shot):
    response = compare(page, refs, branch)
    missing = branch == MISSING
    assert response["right"]["source"]["availability"]["tests"] == ("missing" if missing else "hidden")
    expect(page.locator(ENTRY)).to_contain_text("Недостаточно данных")
    expect(page.locator("[data-rc-count]")).to_have_count(0)
    page.locator(ENTRY).click()
    panel = page.locator(".rc-panel")
    expect(panel).to_contain_text("Оценить влияние можно, когда доступны аналитика и тесты обеих версий")
    expect(panel.locator("a, [data-rc-reason]")).to_have_count(0)
    expect(panel).not_to_contain_text("timeout")
    shot("recheck-missing" if missing else "recheck-guest")


def verify_empty(page, refs, shot):
    compare(page, refs, "main")
    panel = open_list(page, 0)
    expect(panel).to_contain_text("Нет проверок для перепроверки")
    expect(panel.locator("[data-rc-reason]")).to_have_count(0)
    shot("recheck-empty")


def run(browser, work, widths, output):
    state = Store(work)
    sample(state, "helpdesk", "Внутренняя поддержка")
    refs = revisions(work)
    with serve(state) as url:
        for role in ("owner", "guest"):
            password = secrets.token_urlsafe(20)
            state.account(role, password, role + "@example.invalid")
            state.grant(role, "helpdesk", role)
            for width in widths:
                with session(browser, width, output, "recheck-" + role) as (page, shot):
                    login(page, url, role, password)
                    if role == "owner":
                        verify_recheck(page, refs, shot)
                        verify_previous(page, refs, shot)
                        verify_empty(page, refs, shot)
                    verify_limited(page, refs, SLA if role == "guest" else MISSING, shot)
                    print("OK", width, role, flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--screenshots", type=Path)
    parser.add_argument("--width", type=int, nargs="+", default=[1440, 1280, 1024, 390])
    args = parser.parse_args()
    if args.screenshots:
        args.screenshots.mkdir(exist_ok=True, parents=True)
    with TemporaryDirectory() as work, sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=which("chromium"))
        try:
            run(browser, Path(work), args.width, args.screenshots)
        finally:
            browser.close()
