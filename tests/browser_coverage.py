"""Review expectation coverage, reports and deep links in disposable Atlas projects."""

import argparse
from collections import Counter
import os
from pathlib import Path
import secrets
from shutil import which
import subprocess
import sys
from tempfile import TemporaryDirectory
from urllib.parse import parse_qs, urlsplit

from playwright.sync_api import expect, sync_playwright

from browser_canvas import git, login, read, request_url
from browser_company import ROOT, Store, sample, serve
from browser_explore import session, settled, sign_in


AUDIT = '[data-cv-row="save_tests.audit"]'


def open_table(page, url):
    page.goto(url + "#/summary")
    table = page.locator("[data-coverage]")
    expect(table).to_be_visible()
    if page.viewport_size["width"] >= 1280:
        expect(table.locator("summary")).to_be_in_viewport(ratio=0.99)
    table.locator("summary").click()
    expect(table.locator("[data-cv-row]").first).to_be_visible()
    return table


def verify_gap(page, before, shot):
    """Find a missing expectation even when the linked test passed for its four checks."""
    table = open_table(page, before)
    workspace = read(page, "workspace")
    model = workspace["model"]
    source = workspace["source"]
    assert source["revision"] == source["report"]["revision"] == parse_qs(urlsplit(before).query)["revision"][0]
    checks = Counter(f"{sid}.{key}" for sid, case in model["scenarios"].items() for key in case["expects"])
    rows = table.locator("[data-cv-row]")
    assert Counter(rows.evaluate_all("items => items.map(el => el.dataset.cvRow)")) == checks
    expect(table.locator("[data-cv-count]")).to_have_text(f"Показано {len(checks)} из {len(checks)}")
    row = table.locator(AUDIT)
    for rule in ("qa_branch", "fresh_revision"):
        expect(row.locator(f'a[href="#/requirement/{rule}"]')).to_have_text(model["requirements"][rule]["title"])
    expect(row.locator('.cv-missing')).to_have_text("Без теста")
    expect(row.locator('[data-cv-test], [data-cv-status]')).to_have_count(0)
    expect(row.locator(".cv-dash")).to_have_text("—")
    expect(table.locator('[data-cv-row="save_tests.scope"] [data-cv-test]')).to_have_text("qa_commit")
    expect(table.locator('[data-cv-row="save_tests.scope"] [data-cv-status]')).to_have_text("Пройден")
    table.locator("summary").evaluate("el => el.scrollIntoView({block:'start'})")
    shot("coverage-table")
    table.locator("[data-cv-critical]").check()
    important = {f"{sid}.{key}" for sid, case in model["scenarios"].items()
                 if case["priority"] == "critical" for key in case["expects"]}
    assert set(rows.evaluate_all("items => items.map(el => el.dataset.cvRow)")) == important
    table.locator("[data-cv-gap]").check()
    covered = {f"{test['scenario']}.{key}" for test in model["tests"].values() for key in test["covers"]}
    assert set(rows.evaluate_all("items => items.map(el => el.dataset.cvRow)")) == important - covered
    expect(row).to_be_visible()
    shot("coverage-gap")
    main = page.locator("main")
    jump = row.locator("[data-cv-map]")
    jump.scroll_into_view_if_needed()
    top = main.evaluate("el => el.scrollTop")
    jump.click()
    target = page.locator('[data-p-check="audit"].cv-located')
    expect(target).to_be_in_viewport(ratio=0.95)
    expect(target).to_be_focused()
    expect(target).to_contain_text(model["scenarios"]["save_tests"]["expects"]["audit"])
    expect(target).to_have_attribute("data-p-status", "missing")
    assert parse_qs(urlsplit(page.url).query)["revision"] == [source["revision"]]
    assert "check=audit" in page.url
    shot("coverage-map")
    page.go_back()
    expect(table.locator("[data-cv-gap]")).to_be_checked()
    expect(table.locator("[data-cv-critical]")).to_be_checked()
    expect(row).to_be_in_viewport()
    settled(page)
    assert abs(main.evaluate("el => el.scrollTop") - top) <= 2
    row.locator('a[href="#/scenario/save_tests/check/audit"]').click()
    expect(page.locator("#check-audit.selected-check")).to_be_in_viewport()
    expect(page.locator("#check-audit")).to_contain_text(model["scenarios"]["save_tests"]["expects"]["audit"])


def verify_report(page, main, after, shot):
    """A linked test only inherits results for its own revision."""
    row = open_table(page, main).locator(AUDIT)
    expect(row.locator("[data-cv-test]")).to_have_text("qa_commit_audit")
    expect(row.locator("[data-cv-status]")).to_have_text("Нет отчёта")
    assert read(page, "workspace")["source"]["report"] is None
    table = open_table(page, after)
    source = read(page, "workspace")["source"]
    revision = parse_qs(urlsplit(after).query)["revision"][0]
    assert source["revision"] == source["report"]["revision"] == revision
    expect(table.locator(".cv-filters code")).to_have_text(revision[:8])
    expect(row.locator("[data-cv-status]")).to_have_text("Пройден")
    expect(row.locator("[data-cv-test]")).to_have_text("qa_commit_audit")
    row.evaluate("el => el.scrollIntoView({block:'center'})")
    shot("coverage-after")
    row.locator("[data-cv-test]").click()
    expect(page.locator("main")).to_have_attribute("data-route", "#/test/qa_commit_audit")
    expect(page.locator(".run-summary .pill.done")).to_contain_text("Пройден")
    expect(page.locator(".run-commit summary code")).to_have_text(revision[:8])
    assert parse_qs(urlsplit(page.url).query)["revision"] == [revision]


def verify_partial(page, shop, token, shot):
    """Keep test failures, absent test results and missing bindings distinct."""
    source = read(page, "workspace")["source"]
    report = {
        "revision": source["revision"], "created": "2026-03-31T12:00:00Z", "environment": "tmp-ci",
        "results": [{"test": "add_to_korzina", "status": "failed", "steps": ["view", "put"], "checks": []}],
    }
    response = page.request.post(request_url(page, "run"), data=report, headers={"Authorization": "Bearer " + token})
    assert response.ok
    page.reload()
    expect(page.locator(".am-page")).to_be_visible()
    table = open_table(page, shop)
    rows = table.locator("[data-cv-row]")
    expect(rows).to_have_count(4)
    row = table.locator('[data-cv-row="shopping.item"]')
    expect(row).to_have_count(1)
    expect(row.locator("[data-cv-test]")).to_have_text(["add_to_korzina", "basket_item"])
    expect(row.locator("[data-cv-status]")).to_have_text(["Не пройден", "Нет результата"])
    table.locator("summary").evaluate("el => el.scrollIntoView({block:'start'})")
    shot("coverage-partial")
    table.locator("[data-cv-gap]").check()
    assert set(rows.evaluate_all("items => items.map(el => el.dataset.cvRow)")) == {
        "sold_out.unchanged", "sold_out.warning",
    }
    table.locator("[data-cv-critical]").check()
    expect(rows).to_have_count(0)
    expect(table.locator("[data-cv-count]")).to_have_text("Показано 0 из 4")
    expect(table.locator("[data-cv-reset]")).to_be_visible()
    shot("coverage-empty")
    table.locator("[data-cv-reset]").click()
    expect(rows).to_have_count(4)
    expect(table.locator("[data-cv-gap]")).not_to_be_checked()
    expect(table.locator("[data-cv-critical]")).not_to_be_checked()


def verify_guest(page, url, shot):
    """A guest sees the access limitation and no inferred missing-test count."""
    page.goto(url + "#/summary")
    expect(page.locator(".rs-access")).to_contain_text("Сводка ограничена вашими правами")
    expect(page.locator("[data-coverage], .cv-count, [data-cv-row], [data-cv-test]")).to_have_count(0)
    expect(page.locator("main")).not_to_contain_text("Покрытие требований и ожиданий")
    shot("coverage-guest")
    page.goto(url + "#/architecture?view=tests&scenario=save_tests&check=audit")
    expect(page.locator(".am-board")).to_be_visible()
    expect(page.locator("[data-p-check], .cv-located")).to_have_count(0)
    assert "check=audit" not in page.url


def prepare_shop(state):
    sample(state, "storefront", "Магазин")
    repo = state.home / "samples/storefront.git"
    folder = state.home / "shop"
    git(state.home, "clone", "--quiet", str(repo), str(folder))
    (folder / "tests/test_basket.py").write_text(
        "def test_item():\n    basket = ['sku']\n    assert 'sku' in basket\n", encoding="utf-8"
    )
    with (folder / "tests.atlas").open("a", encoding="utf-8") as file:
        file.write('''
test basket_item for shopping {
  target "tests/test_basket.py::test_item - 1:3"
  covers item
}
''')
    git(folder, "add", ".")
    git(folder, "commit", "-qm", "Дополнительная проверка корзины")
    git(folder, "push", "--quiet", "origin", "main")
    return subprocess.check_output(
        [sys.executable, "-m", "tools.admin", "ci-token", "storefront"],
        cwd=ROOT, env=dict(os.environ, ATLAS_HOME=str(state.home)), text=True, timeout=10,
    ).strip()


CASES = ("gap", "report", "partial", "guest")


def run(browser, work, widths, output, cases):
    state = Store(work)
    passwords = {role: secrets.token_urlsafe(20) for role in ("owner", "guest")}
    for role, password in passwords.items():
        state.account(role, password, role + "@example.invalid")
    if "partial" in cases:
        token = prepare_shop(state)
        state.grant("owner", "storefront", "owner")
    if set(cases) - {"partial"}:
        sample(state, "atlas", "Сам Atlas")
        repo = work / "samples/atlas.git"
        for role in passwords:
            state.grant(role, "atlas", role)
    with serve(state) as url:
        atlas = url + "?project=atlas&branch=main&revision="
        for width in widths:
            for case in cases:
                with session(browser, width, output, "coverage-" + case) as (page, shot):
                    if case == "partial":
                        login(page, url, "storefront", "owner", passwords)
                        verify_partial(page, url + "?project=storefront&branch=main", token, shot)
                    elif case == "guest":
                        verify_guest(page, sign_in(page, url, "guest", passwords["guest"]), shot)
                    else:
                        main = sign_in(page, url, "owner", passwords["owner"])
                        if case == "gap":
                            verify_gap(page, atlas + git(repo, "rev-parse", "demo-audit-before").strip(), shot)
                        else:
                            verify_report(page, main, atlas + git(repo, "rev-parse", "demo-audit-after").strip(), shot)
                print("OK", width, case, flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--screenshots", type=Path)
    parser.add_argument("--width", type=int, nargs="+", default=[1440, 1280, 1024, 390])
    parser.add_argument("--case", choices=CASES, nargs="+", default=CASES)
    args = parser.parse_args()
    if args.screenshots:
        args.screenshots.mkdir(exist_ok=True, parents=True)
    with TemporaryDirectory() as work, sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=which("chromium"))
        try:
            run(browser, Path(work), args.width, args.screenshots, args.case)
        finally:
            browser.close()
