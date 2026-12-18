"""Verify the README links against two isolated local commits, with real WSGI results."""

import argparse
from pathlib import Path
import secrets
from shutil import which
from tempfile import TemporaryDirectory
from urllib.parse import parse_qs, urlsplit

from playwright.sync_api import expect, sync_playwright

from browser_canvas import git, read
from browser_company import Store, sample, serve
from browser_explore import session, sign_in


BEFORE = "&tag=demo-audit-before#/test/qa_commit"
COMPARE = "&fromTag=demo-audit-before&toTag=demo-audit-after#/compare"
AFTER = "&tag=demo-audit-after#/test/qa_commit_audit"


def check_report(page, sha, selected, total, checks):
    expect(page.locator("main [data-obs-report=passed]")).to_contain_text("Пройден")
    expect(page.locator("[data-test-coverage] b")).to_have_text([f"{selected} из 5", f"{total} из 5"])
    assert parse_qs(urlsplit(page.url).query)["revision"] == [sha]
    assert "tag=" not in page.url
    source = read(page, "workspace")["source"]
    assert source["revision"] == source["report"]["revision"] == sha
    assert {t["test"]: t["checks"] for t in source["report"]["results"]} == checks


def verify_audit_change(page, atlas, before, after, shot):
    """One passed test, then two, then no run on the working version."""
    find = page.locator
    checks = {"qa_commit": ["scope", "denied", "published", "conflict"]}
    page.goto(atlas + BEFORE)
    check_report(page, before, 4, 4, checks)
    expect(find("[data-first-gap]")).to_contain_text("audit")
    expect(find("[data-check=audit] .unbound")).to_have_text("Без теста")
    shot("lesson-before")
    find("[data-first-gap]").click()
    expect(find("#check-audit.selected-check")).to_be_visible()
    shot("lesson-gap")

    page.goto(atlas + COMPARE)
    expect(find('[data-pick="leftRevision"]')).to_have_value(before)
    expect(find('[data-pick="rightRevision"]')).to_have_value(after)
    expect(find("[data-risk-count]")).to_have_text("+1")
    gain = find('[data-coverage-gain="save_tests.audit"]')
    expect(gain).to_contain_text("Пройден")
    proof = gain.locator("[data-gain-test=qa_commit_audit]")
    expect(proof).to_be_visible()
    assert after in proof.get_attribute("href")
    gain.scroll_into_view_if_needed()
    shot("lesson-compare")
    proof.click()
    checks["qa_commit_audit"] = ["audit"]
    check_report(page, after, 1, 5, checks)
    expect(find("main h1")).to_contain_text("qa_commit_audit")
    expect(find("[data-check=audit] .bound")).to_have_text("Этот тест")
    expect(find("[data-first-gap]")).to_have_count(0)
    shot("lesson-after")
    page.goto(atlas + AFTER)
    check_report(page, after, 1, 5, checks)
    find("[data-obs-open]").click()
    expect(find("[data-obs-check=audit]")).to_have_attribute("data-obs-outcome", "passed")
    find("[data-obs-check=audit]").scroll_into_view_if_needed()
    shot("lesson-confirmed")

    page.goto(atlas + "&tag=demo-audit-after#/test/qa_commit")
    check_report(page, after, 4, 5, checks)
    expect(find("[data-check=audit] .other")).to_have_text("Другой тест")
    expect(find("[data-check=audit] a")).to_contain_text("qa_commit_audit")
    page.goto(atlas + "#/test/qa_commit_audit")
    expect(find("[data-obs-report=unknown]")).to_be_visible()
    source = read(page, "workspace")["source"]
    assert source["revision"] not in (before, after) and source["report"] is None
    shot("lesson-unreported")


def verify_missing_tag(page, atlas, role, shot):
    """Neither an absent tag nor a hidden one may silently fall back to the head."""
    links = (BEFORE, COMPARE)
    if role == "owner":
        links = tuple(link.replace("demo-audit-before", "does-not-exist") for link in links)
    for link in links:
        page.goto(atlas + link)
        expect(page.locator(".signin")).to_contain_text("Тег недоступен")
        expect(page.locator("[data-obs-report], [data-pick], [data-test-coverage]")).to_have_count(0)
    shot("lesson-unavailable")


def run(browser, work, widths, output):
    state = Store(work)
    sample(state, "atlas", "Сам Atlas")
    repo = work / "samples/atlas.git"
    pair = [git(repo, "rev-parse", name).strip() for name in ("demo-audit-before", "demo-audit-after")]
    assert pair[0] != pair[1]
    with serve(state) as url:
        atlas = url + "?project=atlas&branch=main"
        for role in ("owner", "guest"):
            password = secrets.token_urlsafe(24)
            state.account(role, password, role + "@example.invalid")
            state.grant(role, "atlas", role)
            for width in widths:
                with session(browser, width, output, role) as (page, shot):
                    sign_in(page, url, role, password)
                    if role == "owner":
                        verify_audit_change(page, atlas, *pair, shot)
                    verify_missing_tag(page, atlas, role, shot)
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
        run(browser, Path(work), args.width, args.screenshots)
        browser.close()
